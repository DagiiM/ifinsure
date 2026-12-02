from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone
from apps.notifications.models import DeliveryJob, Notification, NotificationPreference, NotifyOutbox
from apps.notifications.services import NotificationService
from apps.notifications.services.outbox_service import process_one

class OutboxTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="outbox@example.test")
        NotificationPreference.objects.filter(user=self.user).update(email_enabled=True)

    def create(self):
        return NotificationService().create_notification(self.user,"Test","Message",channels=["email"])[0]

    def test_atomic_intent_and_rollback(self):
        with patch("apps.notifications.services.delivery_service.send_mail") as send:
            with transaction.atomic():
                self.create()
                transaction.set_rollback(True)
            self.assertEqual(DeliveryJob.objects.count(),0)
            note = self.create()
            self.assertEqual(note.delivery_job.state,"pending")
            send.assert_not_called()

    @skipUnlessDBFeature("has_select_for_update_skip_locked")
    def test_worker_sends_once(self):
        note = self.create()
        with patch("apps.notifications.services.delivery_service.send_mail",return_value=1) as send:
            self.assertTrue(process_one())
            self.assertFalse(process_one())
            send.assert_called_once()
        note.refresh_from_db()
        self.assertEqual(note.delivery_status,"sent")
        self.assertEqual(DeliveryJob.objects.get(notification=note).state,"sent")

    @skipUnlessDBFeature("has_select_for_update_skip_locked")
    def test_ambiguous_job_not_replayed(self):
        note = self.create()
        DeliveryJob.objects.filter(notification=note).update(state="running",started_at=timezone.now()-timezone.timedelta(minutes=11))
        with patch("apps.notifications.services.delivery_service.send_mail") as send:
            self.assertFalse(process_one())
            send.assert_not_called()
        self.assertEqual(DeliveryJob.objects.get(notification=note).state,"uncertain")

    @override_settings(NOTIFY_ENABLED=True)
    def test_notify_intent_does_not_enqueue_legacy_smtp_job(self):
        note = self.create()
        self.assertFalse(DeliveryJob.objects.filter(notification=note).exists())
        self.assertTrue(NotifyOutbox.objects.filter(notification=note).exists())

    @skipUnlessDBFeature("has_select_for_update_skip_locked")
    def test_existing_smtp_job_keeps_its_transport_after_notify_is_enabled(self):
        note = self.create()
        with override_settings(NOTIFY_ENABLED=True), patch(
            "apps.notifications.services.delivery_service.send_mail", return_value=1
        ) as send:
            self.assertTrue(process_one())
            send.assert_called_once()
        self.assertFalse(NotifyOutbox.objects.filter(notification=note).exists())
        note.refresh_from_db()
        self.assertEqual(note.delivery_status, "sent")
