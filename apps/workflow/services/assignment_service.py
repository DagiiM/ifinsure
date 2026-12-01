from typing import Optional, List
from django.db.models import Q, F
from django.core.exceptions import PermissionDenied

from apps.core.services.base import BaseService, service_action
from apps.workflow.models import Ticket, AgentProfile


class AssignmentService(BaseService):
    """
    Service for ticket assignment to agents.
    """
    
    model = AgentProfile
    
    @service_action(audit=True)
    def auto_assign_ticket(self, ticket: Ticket) -> Optional[AgentProfile]:
        """
        Auto-assign ticket to the best available agent.
        """
        from .case_service import linked_case
        ticket = Ticket.objects.select_for_update().get(pk=ticket.pk, is_active=True)
        if linked_case(ticket) or ticket.assigned_to_id or ticket.status not in ("open", "escalated"):
            return None
        available_agents = self.get_available_agents(ticket)
        
        if not available_agents:
            return None
        
        # Select agent with lowest load
        best_agent = min(available_agents, key=lambda a: a.current_load)
        
        best_agent = AgentProfile.objects.select_for_update().get(pk=best_agent.pk)
        if not best_agent.can_handle_ticket(ticket):
            return None
        ticket.assign_to_agent(best_agent, assigned_by=self._current_user)
        
        return best_agent
    
    def get_available_agents(self, ticket: Ticket) -> List[AgentProfile]:
        """
        Get agents who can handle a specific ticket.
        """
        agents = self.model.objects.filter(
            is_active=True,
            is_available=True,
            current_load__lt=F('daily_capacity'),
            workclasses__level__gte=ticket.required_workclass_level
        ).distinct()
        
        # Filter by department
        if ticket.required_department:
            agents = agents.filter(
                Q(department__isnull=True) |
                Q(department=ticket.required_department)
            )
        
        # Filter by monetary limit if applicable
        if ticket.estimated_amount > 0:
            agents = agents.filter(
                workclasses__monetary_limit__gte=ticket.estimated_amount
            )
        
        return [agent for agent in agents if agent.can_handle_ticket(ticket)]
    
    @service_action(audit=True)
    def assign_ticket(self, ticket: Ticket, agent: AgentProfile) -> bool:
        """
        Manually assign a ticket to an agent.
        """
        if not self._current_user or not self._current_user.is_superuser:
            raise PermissionDenied
        from .case_service import linked_case
        ticket = Ticket.objects.select_for_update().get(pk=ticket.pk, is_active=True)
        agent = AgentProfile.objects.select_for_update().get(pk=agent.pk)
        if linked_case(ticket) or ticket.assigned_to_id or ticket.status not in ("open", "escalated") or not agent.can_handle_ticket(ticket):
            return False
        ticket.assign_to_agent(agent, assigned_by=self._current_user)
        return True
    
    @service_action(audit=True)
    def pick_ticket(self, ticket: Ticket, agent: AgentProfile) -> bool:
        """
        Agent picks a ticket for themselves.
        """
        from .case_service import linked_case, REVIEW
        relation = linked_case(ticket)
        case = None
        if relation:
            model, pk = relation
            case = model.objects.select_for_update().filter(pk=pk, is_active=True).first()
            if not case or case.status not in REVIEW:
                return False
        ticket = Ticket.objects.select_for_update().get(pk=ticket.pk, is_active=True)
        agent = AgentProfile.objects.select_for_update().get(pk=agent.pk)
        if not self._current_user or self._current_user.pk != agent.user_id:
            raise PermissionDenied
        if not agent.can_handle_ticket(ticket) or ticket.status not in ('open', 'escalated'):
            return False

        if ticket.assigned_to is not None:
            return False
        
        if case is not None:
            field = "assigned_adjuster" if ticket.ticket_type == "claim" else "assigned_agent"
            if getattr(case, field + "_id") not in (None, agent.user_id):
                return False
            # QuerySet update avoids recursive signal; ticket and case share one transaction.
            type(case).objects.filter(pk=case.pk).update(**{field: agent.user})
        ticket.pick(agent)
        return True
    
    @service_action(audit=True)
    def escalate_ticket(self, ticket: Ticket, reason: str) -> bool:
        """
        Escalate a ticket to a higher level.
        """
        ticket = Ticket.objects.select_for_update().get(pk=ticket.pk, is_active=True)
        user = self._current_user
        if not user or (not user.is_superuser and (not ticket.assigned_to_id or ticket.assigned_to.user_id != user.pk)):
            raise PermissionDenied
        from .case_service import linked_case
        # Case escalation requires an insurance-domain reassignment, not ticket-only changes.
        if linked_case(ticket) or ticket.status not in ("assigned", "in_progress", "pending_approval", "pending_customer"):
            return False
        if ticket.required_workclass_level >= 5:
            return False  # Already at max level
        
        ticket.escalate(reason, self._current_user)
        
        # Try to auto-assign to available senior agent
        self.auto_assign_ticket(ticket)
        
        return True
