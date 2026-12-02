"""The outbox and dispatcher: keys never change, uncertainty is retried not failed,
accepted is not delivered, and the user-facing status stays honest."""
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.checks import run_checks
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.notifications.models import Notification, NotifyOutbox
from apps.notifications.notify import client as nc
from apps.notifications.notify.contract import ValidationError
from apps.notifications.notify.client import Accepted, Detail, Message
from apps.notifications.notify_fakeserver import FakeNotify, accepted, error, message
from apps.notifications.services import DeliveryService, NotificationService, NotifyOutboxService
from apps.notifications.services.notify_outbox_service import ContentChanged, normalize_phone

User = get_user_model()


def msg(id="ntf_1", status="queued", sandbox=True, channel="email"):
    return Message(id, channel, "a@example.com", "Hi", status, sandbox, 1, 0)


class ScriptedClient:
    """Plays back a list of results (exceptions are raised) and records every call."""

    def __init__(self, sends=(), gets=()):
        self.sends, self.gets = list(sends), list(gets)
        self.sent, self.fetched = [], []

    def send(self, notification, key):
        self.sent.append((notification, key))
        result = self.sends.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    def get(self, notification_id):
        self.fetched.append(notification_id)
        result = self.gets.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def enqueue(service=None, **kw):
    kw.setdefault("event_kind", "claim.decided")
    kw.setdefault("event_id", "c1")
    kw.setdefault("channel", "email")
    kw.setdefault("to", "a@example.com")
    kw.setdefault("subject", "Your claim")
    kw.setdefault("body", "It was approved.")
    return (service or NotifyOutboxService(ScriptedClient())).enqueue(**kw)


def make_due(row):
    NotifyOutbox.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))


class EnqueueTests(TestCase):
    def test_same_event_is_one_row_with_a_stable_key(self):
        first = enqueue()
        second = enqueue()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(NotifyOutbox.objects.count(), 1)
        self.assertTrue(first.idempotency_key.startswith("ifinsure-"))

    def test_different_channel_or_recipient_is_a_different_intent(self):
        a = enqueue()
        b = enqueue(channel="sms", to="+254712345678", subject=None)
        c = enqueue(to="b@example.com")
        self.assertEqual(len({a.idempotency_key, b.idempotency_key, c.idempotency_key}), 3)

    def test_changed_content_for_the_same_event_is_refused(self):
        enqueue()
        with self.assertRaises(ContentChanged):
            enqueue(body="It was declined.")
        self.assertEqual(NotifyOutbox.objects.get().body, "It was approved.")

    def test_invalid_content_is_recorded_as_rejected_without_a_network_call(self):
        client = ScriptedClient()
        row = enqueue(NotifyOutboxService(client), channel="email", to="not-an-email")
        row.refresh_from_db()
        self.assertEqual((row.status, row.last_error_code), ("rejected", "validation_error"))
        self.assertEqual(NotifyOutboxService(client).run_due(), {k: 0 for k in ("sent", "accepted", "retry", "rejected", "parked", "polled")})
        self.assertEqual(client.sent, [])

    def test_local_numbers_become_e164_and_nothing_is_guessed(self):
        self.assertEqual(normalize_phone("0712 345 678", "254"), "+254712345678")
        self.assertEqual(normalize_phone("+254 712-345-678", "254"), "+254712345678")
        self.assertEqual(normalize_phone("00254712345678", "254"), "+254712345678")
        self.assertEqual(normalize_phone("254712345678", "254"), "254712345678")  # left alone, then refused
        self.assertEqual(normalize_phone("0712345678", ""), "0712345678")
        row = enqueue(channel="sms", to="712345678", subject=None)
        self.assertEqual(row.status, "rejected")

    def test_not_a_notify_channel(self):
        with self.assertRaises(ValidationError):
            enqueue(channel="push")


class SendTests(TestCase):
    def test_uncertain_outcomes_retry_under_the_same_key_then_accept(self):
        row = enqueue()
        key = row.idempotency_key
        client = ScriptedClient(sends=[nc.Uncertain("timed out"), nc.Transport("could not connect"),
                                       nc.Unavailable("x", status=503), Accepted(msg(), False)])
        service = NotifyOutboxService(client)
        for _ in range(3):
            make_due(row)
            service.run_due()
            row.refresh_from_db()
            self.assertEqual(row.status, "pending")
            self.assertGreater(row.next_attempt_at, timezone.now())
        make_due(row)
        service.run_due()
        row.refresh_from_db()
        self.assertEqual(row.status, "accepted")
        self.assertEqual(row.notify_message_id, "ntf_1")
        self.assertEqual(row.attempts, 4)
        self.assertEqual({k for _, k in client.sent}, {key}, "every attempt used the one key")
        self.assertEqual(row.idempotency_key, key)

    def test_a_not_yet_due_row_is_left_alone(self):
        row = enqueue()
        NotifyOutbox.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() + timedelta(hours=1))
        client = ScriptedClient()
        NotifyOutboxService(client).run_due()
        self.assertEqual(client.sent, [])

    def test_queue_full_honours_retry_after(self):
        row = enqueue()
        service = NotifyOutboxService(ScriptedClient(sends=[nc.QueueFull(retry_after=900)]))
        make_due(row)
        service.run_due()
        row.refresh_from_db()
        self.assertGreaterEqual(row.next_attempt_at, timezone.now() + timedelta(seconds=890))

    def test_conflict_is_parked_never_resent_with_a_new_key(self):
        row = enqueue()
        client = ScriptedClient(sends=[nc.IdempotencyConflict()])
        make_due(row)
        NotifyOutboxService(client).run_due()
        row.refresh_from_db()
        self.assertEqual((row.status, row.last_error_code), ("parked", "idempotency_conflict"))
        NotifyOutboxService(client).run_due()
        self.assertEqual(len(client.sent), 1)

    def test_refusals_are_final_and_keep_the_engine_code(self):
        row = enqueue()
        make_due(row)
        NotifyOutboxService(ScriptedClient(sends=[nc.Rejected("no", status=422, error_code="recipient_suppressed")])).run_due()
        row.refresh_from_db()
        self.assertEqual((row.status, row.last_error_code), ("rejected", "recipient_suppressed"))
        self.assertIsNotNone(row.finished_at)

    def test_bad_credentials_and_protocol_errors_park_the_row(self):
        for error_, code in ((nc.Unauthorized(), "unauthorized"), (nc.Forbidden("no"), "forbidden"), (nc.Protocol("odd"), "protocol_violation")):
            with self.subTest(code=code):
                NotifyOutbox.objects.all().delete()
                row = enqueue()
                make_due(row)
                NotifyOutboxService(ScriptedClient(sends=[error_])).run_due()
                row.refresh_from_db()
                self.assertEqual((row.status, row.last_error_code), ("parked", code))

    @override_settings(NOTIFY_MAX_ATTEMPTS=2)
    def test_retries_are_bounded_and_parked_not_dropped(self):
        row = enqueue()
        service = NotifyOutboxService(ScriptedClient(sends=[nc.Uncertain("a"), nc.Uncertain("b")]))
        for _ in range(2):
            make_due(row)
            service.run_due()
        row.refresh_from_db()
        self.assertEqual((row.status, row.last_error_code), ("parked", "retries_exhausted"))

    def test_edited_content_is_never_sent(self):
        row = enqueue()
        NotifyOutbox.objects.filter(pk=row.pk).update(body="Something else entirely")
        make_due(row)
        client = ScriptedClient()
        NotifyOutboxService(client).run_due()
        row.refresh_from_db()
        self.assertEqual((row.status, row.last_error_code), ("parked", "content_changed"))
        self.assertEqual(client.sent, [])

    def test_sandbox_mismatch_keeps_the_accepted_id_and_flags_it(self):
        row = enqueue()
        make_due(row)
        NotifyOutboxService(ScriptedClient(sends=[nc.SandboxMismatch(expected=False, actual=True, message_id="ntf_9")])).run_due()
        row.refresh_from_db()
        self.assertEqual((row.status, row.notify_message_id, row.last_error_code), ("accepted", "ntf_9", "sandbox_mismatch"))
        self.assertTrue(row.sandbox)


class PollTests(TestCase):
    def accepted_row(self, notification=None):
        row = enqueue(notification=notification)
        make_due(row)
        NotifyOutboxService(ScriptedClient(sends=[Accepted(msg(), False)])).run_due()
        row.refresh_from_db()
        make_due(row)
        return row

    def poll(self, row, *results):
        client = ScriptedClient(gets=list(results))
        NotifyOutboxService(client).run_due()
        row.refresh_from_db()
        return client

    def test_sent_and_unknown_are_not_failure_and_never_resent(self):
        for status in ("sent", "unknown"):
            with self.subTest(status=status):
                NotifyOutbox.objects.all().delete()
                row = self.accepted_row()
                client = self.poll(row, Detail(msg(status=status), []))
                self.assertEqual((row.status, row.notify_status), ("accepted", status))
                self.assertIsNone(row.finished_at)
                self.assertGreater(row.next_attempt_at, timezone.now())
                self.assertEqual(client.sent, [])

    def test_delivered_is_terminal_and_stops_polling(self):
        row = self.accepted_row()
        self.poll(row, Detail(msg(status="delivered"), []))
        self.assertEqual(row.notify_status, "delivered")
        self.assertIsNotNone(row.finished_at)
        self.assertIsNone(row.next_attempt_at)

    def test_failed_and_dead_letter_are_the_only_failures(self):
        for status in ("failed", "dead_letter"):
            with self.subTest(status=status):
                NotifyOutbox.objects.all().delete()
                row = self.accepted_row()
                self.poll(row, Detail(msg(status=status), []))
                self.assertIsNotNone(row.finished_at)

    def test_user_notification_status_follows_notify_honestly(self):
        user = User.objects.create_user(email="u@example.com", password="x-pass-12345")
        for status, expected in (("queued", "pending"), ("sent", "sent"), ("unknown", "sent"),
                                 ("delivered", "delivered"), ("failed", "failed"), ("dead_letter", "failed")):
            with self.subTest(status=status):
                NotifyOutbox.objects.all().delete()
                note = Notification.objects.create(recipient=user, title="T", message="M", channel="email")
                row = self.accepted_row(note)
                self.poll(row, Detail(msg(status=status), []))
                note.refresh_from_db()
                self.assertEqual(note.delivery_status, expected)
                self.assertEqual(note.delivered_at is not None, status == "delivered")

    def test_transient_lookup_failure_backs_off_without_resending(self):
        row = self.accepted_row()
        client = self.poll(row, nc.Transport("could not connect"))
        self.assertEqual(row.status, "accepted")
        self.assertEqual(row.last_error_code, "transport")
        self.assertEqual(client.sent, [])

    def test_unknown_message_id_is_parked(self):
        row = self.accepted_row()
        self.poll(row, nc.NotFound())
        self.assertEqual((row.status, row.last_error_code), ("parked", "notify_message_missing"))

    def test_polling_stops_after_its_budget_and_the_last_status_stays(self):
        row = self.accepted_row()
        NotifyOutbox.objects.filter(pk=row.pk).update(polls=19)
        make_due(row)
        self.poll(row, Detail(msg(status="unknown"), []))
        self.assertIsNone(row.next_attempt_at)
        self.assertEqual(row.notify_status, "unknown")


class DeliveryServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="u@example.com", password="x-pass-12345", phone="0712 345 678")

    def note(self, channel):
        return Notification.objects.create(recipient=self.user, title="Claim approved", message="See your claim.", channel=channel)

    def test_sms_without_notify_fails_honestly_instead_of_pretending_to_deliver(self):
        note = self.note("sms")
        self.assertFalse(DeliveryService().deliver(note, "sms"))
        note.refresh_from_db()
        self.assertEqual(note.delivery_status, "failed")
        self.assertIn("nothing was sent", note.delivery_error)
        self.assertIsNone(note.delivered_at)

    def test_push_without_a_provider_fails_honestly(self):
        note = self.note("push")
        self.assertFalse(DeliveryService().deliver(note, "push"))
        note.refresh_from_db()
        self.assertEqual(note.delivery_status, "failed")

    def test_email_without_notify_still_uses_the_mail_backend(self):
        note = self.note("email")
        self.assertTrue(DeliveryService().deliver(note, "email"))
        self.assertEqual(len(mail.outbox), 1)
        note.refresh_from_db()
        self.assertEqual(note.delivery_status, "delivered")

    @override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="http://127.0.0.1:9", NOTIFY_API_KEY="k", NOTIFY_EXPECT_SANDBOX="true")
    def test_with_notify_on_messages_are_queued_and_stay_pending_not_delivered(self):
        email, sms = self.note("email"), self.note("sms")
        self.assertTrue(DeliveryService().deliver(email, "email"))
        self.assertTrue(DeliveryService().deliver(sms, "sms"))
        self.assertEqual(len(mail.outbox), 0, "the mail backend is bypassed when Notify is on")
        for note in (email, sms):
            note.refresh_from_db()
            self.assertEqual(note.delivery_status, "pending")
            self.assertIsNone(note.delivered_at)
        rows = {r.channel: r for r in NotifyOutbox.objects.all()}
        self.assertEqual(rows["sms"].recipient, "+254712345678")
        self.assertEqual(rows["email"].subject, "Claim approved")
        self.assertTrue(all(r.status == "pending" for r in rows.values()))

    @override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="http://127.0.0.1:9", NOTIFY_API_KEY="k", NOTIFY_EXPECT_SANDBOX="true")
    def test_queueing_twice_does_not_double_send(self):
        note = self.note("email")
        DeliveryService().deliver(note, "email")
        DeliveryService().deliver(note, "email")
        self.assertEqual(NotifyOutbox.objects.count(), 1)

    @override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="http://127.0.0.1:9", NOTIFY_API_KEY="k", NOTIFY_EXPECT_SANDBOX="true")
    def test_missing_address_fails_instead_of_queueing(self):
        self.user.phone = ""
        self.user.save()
        note = self.note("sms")
        self.assertFalse(DeliveryService().deliver(note, "sms"))
        note.refresh_from_db()
        self.assertEqual(note.delivery_status, "failed")
        self.assertEqual(NotifyOutbox.objects.count(), 0)

    @override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="http://127.0.0.1:9", NOTIFY_API_KEY="k", NOTIFY_EXPECT_SANDBOX="true")
    def test_notification_service_path_queues_email_and_keeps_in_app_immediate(self):
        created = NotificationService().create_notification(self.user, "Hello", "World", channels=["in_app", "email"])
        self.assertEqual({n.channel for n in created}, {"in_app", "email"})
        self.assertEqual(NotifyOutbox.objects.count(), 1)


class ConfigAndCommandTests(TestCase):
    def test_check_is_silent_when_disabled_and_strict_when_enabled(self):
        self.assertEqual([e for e in run_checks() if e.id == "notifications.E001"], [])
        with override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="http://example.com", NOTIFY_API_KEY="", NOTIFY_EXPECT_SANDBOX=""):
            texts = " ".join(e.msg for e in run_checks() if e.id == "notifications.E001")
        self.assertIn("NOTIFY_BASE_URL", texts)
        self.assertIn("NOTIFY_API_KEY", texts)
        self.assertIn("NOTIFY_EXPECT_SANDBOX", texts)

    def test_sandbox_expectation_is_never_assumed(self):
        with override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="https://notify.example.com", NOTIFY_API_KEY="k", NOTIFY_EXPECT_SANDBOX=""):
            self.assertTrue([e for e in run_checks() if e.id == "notifications.E001"])
        with override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="https://notify.example.com", NOTIFY_API_KEY="k", NOTIFY_EXPECT_SANDBOX="false"):
            self.assertEqual([e for e in run_checks() if e.id == "notifications.E001"], [])

    def test_command_refuses_when_disabled_or_misconfigured(self):
        with self.assertRaises(CommandError):
            call_command("notify_dispatch", stdout=StringIO())
        with override_settings(NOTIFY_ENABLED=True, NOTIFY_BASE_URL="", NOTIFY_API_KEY="", NOTIFY_EXPECT_SANDBOX=""):
            with self.assertRaises(CommandError):
                call_command("notify_dispatch", stdout=StringIO())

    def test_end_to_end_over_http_accepted_then_delivered(self):
        calls = {"n": 0}

        def script(request):
            if request["method"] == "POST":
                return accepted(message(id="ntf_e2e", status="queued"))
            return (200, {}, __import__("json").dumps({"data": message(id="ntf_e2e", status="delivered"), "events": []}))

        user = User.objects.create_user(email="e2e@example.com", password="x-pass-12345")
        note = Notification.objects.create(recipient=user, title="Hi", message="There", channel="email")
        with FakeNotify(script) as server, override_settings(
            NOTIFY_ENABLED=True, NOTIFY_BASE_URL=server.url, NOTIFY_API_KEY="svc-key-123", NOTIFY_EXPECT_SANDBOX="true",
        ):
            DeliveryService().deliver(note, "email")
            out = StringIO()
            call_command("notify_dispatch", stdout=out)
            self.assertIn("accepted=1", out.getvalue())
            note.refresh_from_db()
            self.assertEqual(note.delivery_status, "pending")  # accepted is not delivered
            row = NotifyOutbox.objects.get()
            self.assertEqual(row.notify_message_id, "ntf_e2e")
            make_due(row)
            call_command("notify_dispatch", stdout=out)
        note.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual((row.notify_status, note.delivery_status), ("delivered", "delivered"))
        posts = [r for r in server.requests if r["method"] == "POST"]
        self.assertEqual(len(posts), 1, "polling never resends")
        self.assertEqual(posts[0]["headers"]["idempotency-key"], row.idempotency_key)

    def test_end_to_end_a_timeout_then_recovery_reuses_the_key(self):
        state = {"slow": True}

        def script(request):
            if request["method"] == "POST" and state["slow"]:
                state["slow"] = False
                return accepted() + (1.0,)
            return accepted(message(id="ntf_ok"), replayed=not state["slow"] and len([r for r in server.requests if r["method"] == "POST"]) > 1)

        with FakeNotify(script) as server, override_settings(
            NOTIFY_ENABLED=True, NOTIFY_BASE_URL=server.url, NOTIFY_API_KEY="svc-key-123",
            NOTIFY_EXPECT_SANDBOX="true", NOTIFY_TIMEOUT_SECONDS=0.2,
        ):
            row = enqueue(NotifyOutboxService())
            make_due(row)
            NotifyOutboxService().run_due()
            row.refresh_from_db()
            self.assertEqual((row.status, row.last_error_code), ("pending", "uncertain"))
            make_due(row)
            NotifyOutboxService().run_due()
            row.refresh_from_db()
        self.assertEqual(row.status, "accepted")
        keys = {r["headers"]["idempotency-key"] for r in server.requests}
        self.assertEqual(keys, {row.idempotency_key})
        self.assertGreaterEqual(len(server.requests), 2)
