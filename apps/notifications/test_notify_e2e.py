"""Against a REAL ifinsta/notify server in sandbox mode. Skipped unless
NOTIFY_E2E_ENDPOINT and NOTIFY_E2E_KEY are set; tools/notify_e2e.sh starts the stack.

Sandbox only: every provider is a simulator, so this proves the wire contract and the
outbox logic, not that a real phone or inbox receives anything."""
import os
import time
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.notifications.models import Notification, NotifyOutbox
from apps.notifications.notify import client as nc
from apps.notifications.notify.client import NotifyClient
from apps.notifications.notify.contract import Notification as Wire, derive_key
from apps.notifications.services import DeliveryService, NotifyOutboxService

ENDPOINT = os.environ.get("NOTIFY_E2E_ENDPOINT", "")
KEY = os.environ.get("NOTIFY_E2E_KEY", "")
User = get_user_model()


def unique(label):
    return derive_key("ifinsure_e2e", [label, uuid.uuid4().hex])


def sample(channel, who):
    body = "Your claim was approved."
    if channel == "email":
        return Wire("email", f"{who}@example.com", "Claim approved", body)
    if channel in ("sms", "whatsapp"):
        return Wire(channel, "+254712345678", None, body)
    return Wire("in_app", who, "Claim approved", body)


def until_terminal(client, message_id, seconds=20):
    deadline = time.monotonic() + seconds
    while True:
        detail = client.get(message_id)
        if detail.message.is_terminal or time.monotonic() > deadline:
            return detail
        time.sleep(0.2)


@__import__("unittest").skipUnless(ENDPOINT and KEY, "needs a running notify server (tools/notify_e2e.sh)")
class RealNotifyTests(TestCase):
    def connect(self, **kw):
        return NotifyClient(ENDPOINT, kw.pop("key", KEY), trust_env=False, **kw)

    def test_health_and_every_channel_reaches_a_terminal_state(self):
        client = self.connect(expect_sandbox=True)
        client.health()
        for channel in ("email", "sms", "whatsapp", "in_app"):
            with self.subTest(channel=channel):
                accepted = client.send(sample(channel, uuid.uuid4().hex[:8]), unique(channel))
                self.assertFalse(accepted.replayed)
                self.assertTrue(accepted.message.sandbox)
                detail = until_terminal(client, accepted.message.id)
                self.assertEqual(detail.message.status, "delivered", detail.events)
                self.assertTrue(detail.events)

    def test_replay_returns_the_same_message_and_changed_content_conflicts(self):
        client = self.connect()
        note, key = sample("email", uuid.uuid4().hex[:8]), unique("replay")
        first, again = client.send(note, key), client.send(note, key)
        self.assertFalse(first.replayed)
        self.assertTrue(again.replayed)
        self.assertEqual(first.message.id, again.message.id)
        changed = Wire("email", note.to, note.subject, "Different words")
        with self.assertRaises(nc.IdempotencyConflict):
            client.send(changed, key)

    def test_credentials_and_modes_are_enforced(self):
        with self.assertRaises(nc.Unauthorized):
            self.connect(key="nt_test_wrong_key").send(sample("sms", "x"), unique("denied"))
        with self.assertRaises(nc.SandboxMismatch) as ctx:
            self.connect(expect_sandbox=False).send(sample("sms", "x"), unique("mode"))
        self.assertTrue(ctx.exception.actual)
        self.assertTrue(ctx.exception.message_id)  # the accepted message is not lost
        with self.assertRaises(nc.NotFound):
            self.connect().get("ntf_does_not_exist")

    def test_ifinsure_outbox_delivers_email_and_sms_end_to_end(self):
        user = User.objects.create_user(email=f"{uuid.uuid4().hex[:8]}@example.com", password="x-pass-12345", phone="0712 345 678")
        notes = [Notification.objects.create(recipient=user, title="Claim approved", message="Your claim was approved.", channel=ch)
                 for ch in ("email", "sms")]
        with override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL=ENDPOINT, NOTIFY_API_KEY=KEY,
                               NOTIFY_EXPECT_SANDBOX="true", NOTIFY_TIMEOUT_SECONDS=10):
            for note in notes:
                self.assertTrue(DeliveryService().deliver(note, note.channel))
                note.refresh_from_db()
                self.assertEqual(note.delivery_status, "pending")  # queued is not delivered
            service = NotifyOutboxService()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                NotifyOutbox.objects.filter(finished_at__isnull=True, status__in=["pending", "accepted"]).update(
                    next_attempt_at=timezone.now())
                service.run_due()
                if not NotifyOutbox.objects.filter(finished_at__isnull=True).exists():
                    break
                time.sleep(0.3)
        rows = list(NotifyOutbox.objects.all())
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual((row.status, row.notify_status, row.sandbox), ("accepted", "delivered", True), row.last_error)
            self.assertEqual(row.attempts, 1, "one send; polling never resends")
        for note in notes:
            note.refresh_from_db()
            self.assertEqual(note.delivery_status, "delivered")
        sms = NotifyOutbox.objects.get(channel="sms")
        self.assertEqual(sms.recipient, "+254712345678")  # normalised from 0712 345 678
