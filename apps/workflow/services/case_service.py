"""Idempotent case-to-review-queue synchronization.

The insurance case is authoritative. A ticket never issues a policy, settles a
claim, or collects a payment. Draft tickets from older deployments are quarantined
by an explicit reconciliation command, not silently deleted.
"""
from decimal import Decimal
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone
from apps.workflow.models import Department, Ticket, TicketActivity, AgentProfile

ACTIVE = ("open", "assigned", "in_progress", "pending_customer", "pending_approval", "escalated")
REVIEW = ("submitted", "under_review", "investigating")
DECIDED = ("approved", "partially_approved", "rejected", "paid", "closed", "cancelled")

@transaction.atomic
def synchronize_case(model, pk):
    case = model.objects.select_for_update().filter(pk=pk, is_active=True).first()
    if case is None:
        return None
    claim = model._meta.label_lower == "claims.claim"
    if not claim and model._meta.label_lower != "policies.policyapplication":
        return None
    if case.status not in REVIEW + DECIDED:
        return None
    ct = ContentType.objects.get_for_model(model)
    kind = "claim" if claim else "policy"
    tickets = Ticket.objects.select_for_update().filter(content_type=ct, object_id=str(pk), ticket_type=kind, is_active=True).order_by("created_at", "pk")
    ticket = tickets.first()
    if ticket is None and case.status not in REVIEW:
        return None
    customer = case.claimant if claim else case.applicant
    assignee_id = case.assigned_adjuster_id if claim else case.assigned_agent_id
    amount = case.claimed_amount if claim else (case.calculated_premium or Decimal("0"))
    priority = "urgent" if amount > 500000 else "high" if amount > 100000 else "medium" if amount > 50000 else "low"
    if ticket is None:
        from apps.workflow.services.ticket_service import TicketService
        department, _ = Department.objects.get_or_create(code="CLAIMS" if claim else "POLICIES",
            defaults={"name": "Claims Department" if claim else "Policy Department"})
        ticket = TicketService(user=customer).create_ticket(ticket_type=kind,
            subject=("Claim: " + case.claim_number) if claim else ("Application: " + case.application_number),
            priority=priority, customer=customer, linked_object=case, estimated_amount=amount,
            required_department=department, auto_assign=False)
    if case.status in DECIDED:
        if ticket.status in ACTIVE:
            ticket.resolve("Insurance review completed: " + case.status, case.reviewed_by)
        return ticket
    # Previously generated draft tickets are refreshed on actual submission.
    if ticket.estimated_amount != amount:
        ticket.estimated_amount = amount
        ticket.save()
    # Domain review assignment is authoritative. Do not assign unrelated staff
    # or automatically transfer ownership of sensitive cases.
    if assignee_id and ticket.status in ACTIVE:
        agent = AgentProfile.objects.select_for_update().filter(user_id=assignee_id, is_active=True).first()
        if agent and ticket.assigned_to_id != agent.pk:
            if ticket.assigned_to_id:
                ticket.assigned_to.decrement_load()
            ticket.assign_to_agent(agent, assigned_by=case.reviewed_by)
    return ticket

def linked_case(ticket):
    if not ticket.content_type_id or not ticket.object_id:
        return None
    if (ticket.content_type.app_label, ticket.content_type.model) not in (
        ("claims", "claim"), ("policies", "policyapplication")):
        return None
    return ticket.content_type.model_class(), ticket.object_id
