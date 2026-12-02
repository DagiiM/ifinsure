"""Process committed notification jobs outside the request transaction."""
from django.db import transaction, connection
from django.utils import timezone
from apps.notifications.models import DeliveryJob, Notification, NotificationPreference
from .delivery_service import DeliveryService

def enqueue(notification):
    return DeliveryJob.objects.get_or_create(notification=notification)[0]

@transaction.atomic
def claim_next():
    # Do not replay a send whose outcome is unknown (e.g. worker died after SMTP).
    now = timezone.now()
    DeliveryJob.objects.filter(state="running", started_at__lt=now-timezone.timedelta(minutes=10)).update(state="uncertain", finished_at=now)
    if not connection.features.has_select_for_update:
        raise RuntimeError("Outbox worker requires PostgreSQL row locks.")
    job = DeliveryJob.objects.select_for_update(skip_locked=True).filter(state="pending").order_by("id").first()
    if job:
        job.state = "running"
        job.started_at = now
        job.save(update_fields=["state","started_at"])
        return job.pk
    return None

def process_one():
    job_id = claim_next()
    if job_id is None:
        return False
    job = DeliveryJob.objects.select_related("notification__recipient").get(pk=job_id)
    note = job.notification
    allowed = (note.is_active and note.recipient.is_active and note.channel == "email"
               and (not note.expires_at or note.expires_at > timezone.now())
               and NotificationPreference.objects.filter(user_id=note.recipient_id, email_enabled=True).exists())
    state = "cancelled"
    if allowed:
        try:
            # SMTP acceptance is not proof of receipt. No retries after ambiguous failure.
            state = "sent" if DeliveryService().deliver(note, "email", use_notify=False) else "uncertain"
        except Exception:
            state = "uncertain"
    with transaction.atomic():
        updated = DeliveryJob.objects.filter(pk=job_id,state="running").update(state=state, finished_at=timezone.now())
        if updated and state == "cancelled":
            Notification.objects.filter(pk=note.pk).update(delivery_status="failed",delivery_error="Delivery cancelled")
    return True
