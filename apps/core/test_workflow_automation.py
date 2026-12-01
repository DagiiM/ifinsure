from decimal import Decimal
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from apps.crm.models import InsuranceProvider, InsuranceProduct
from apps.policies.models import PolicyApplication
from apps.policies.services import PolicyService
from apps.workflow.models import Ticket, AgentProfile, WorkClass
from apps.workflow.services import AssignmentService, TicketService

class WorkflowAutomationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.customer = User.objects.create_user(email="workflow-customer@example.test")
        self.user = User.objects.create_user(email="workflow-agent@example.test", user_type="agent")
        provider = InsuranceProvider.objects.create(name="Workflow insurer", code="WF")
        product = InsuranceProduct.objects.create(provider=provider, name="Test", code="WF-P", base_premium=Decimal("100"), premium_type="fixed", application_payment_mode="none")
        self.case = PolicyApplication.objects.create(applicant=self.customer, product=product,
            requested_coverage=Decimal("1000"), payment_frequency="annual")
        self.tickets = Ticket.objects.filter(content_type=ContentType.objects.get_for_model(self.case), object_id=str(self.case.pk))
    def test_submission_once_and_domain_decision_closes_review(self):
        self.assertFalse(self.tickets.exists())
        self.case = PolicyService(user=self.customer).submit_application(self.case)
        self.case.save()
        self.assertEqual(self.tickets.count(), 1)
        ticket = self.tickets.get()
        self.assertEqual(ticket.estimated_amount, self.case.calculated_premium)
        agent = AgentProfile.objects.get(user=self.user)
        agent.department = ticket.required_department
        agent.save()
        workclass = WorkClass.objects.create(name="Reviewer", code="WF-R", level=3, monetary_limit=1000)
        agent.workclasses.add(workclass)
        self.assertTrue(AssignmentService(user=self.user).pick_ticket(ticket, agent))
        self.case.refresh_from_db()
        self.assertEqual(self.case.assigned_agent_id, self.user.pk)
        with self.assertRaises(ValueError):
            TicketService(user=self.user).resolve_ticket(ticket, "Bypass")
        PolicyService(user=self.user).approve_application(self.case)
        ticket.refresh_from_db()
        agent.refresh_from_db()
        self.assertEqual(ticket.status, "resolved")
        self.assertEqual(agent.current_load, 0)
