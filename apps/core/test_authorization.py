from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from apps.workflow.models import Ticket, AgentProfile
from apps.workflow.services import TicketService, AssignmentService

class AssignedTicketAuthorizationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(email="assigned@example.test", password="test-pass-123", user_type="agent")
        self.other = User.objects.create_user(email="unassigned@example.test", password="test-pass-123", user_type="agent")
        self.agent, _ = AgentProfile.objects.get_or_create(user=self.owner)
        self.ticket = Ticket.objects.create(ticket_type="general", subject="Private ticket", assigned_to=self.agent, status="assigned")
    def test_other_agent_cannot_add_note(self):
        with self.assertRaises(PermissionDenied):
            TicketService(user=self.other).add_note(self.ticket, "Forbidden")
    def test_other_agent_cannot_escalate(self):
        with self.assertRaises(PermissionDenied):
            AssignmentService(user=self.other).escalate_ticket(self.ticket, "Forbidden")
    def test_other_agent_cannot_resolve(self):
        with self.assertRaises(PermissionDenied):
            TicketService(user=self.other).resolve_ticket(self.ticket, "Forbidden")
    def test_assigned_agent_can_add_note(self):
        activity = TicketService(user=self.owner).add_note(self.ticket, "Authorized")
        self.assertEqual(activity.note, "Authorized")
