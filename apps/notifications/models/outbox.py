"""Outbox for messages handed to Notify.

One row is one *intent to notify*. Its idempotency key is derived from the business
event when the row is created and never changes; every retry reuses it. Content is
never edited after the first send attempt: a changed message is a new event.
"""
from django.db import models
from django.conf import settings

from apps.core.models import SimpleBaseModel


class NotifyOutbox(SimpleBaseModel):
    STATUS_PENDING = 'pending'      # not yet accepted by Notify; will be (re)sent with the same key
    STATUS_ACCEPTED = 'accepted'    # Notify holds it durably (accepted is not delivered)
    STATUS_REJECTED = 'rejected'    # refused for good (invalid content, suppressed recipient ...)
    STATUS_PARKED = 'parked'        # needs a person: key conflict, bad credentials, retries exhausted
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_ACCEPTED, 'Accepted'),
        (STATUS_REJECTED, 'Rejected'),
        (STATUS_PARKED, 'Needs attention'),
    ]

    event_kind = models.CharField(max_length=64, help_text='What happened, e.g. claim.decided')
    event_id = models.CharField(max_length=100, help_text='Which one, e.g. the claim id')
    idempotency_key = models.CharField(
        max_length=128, unique=True, editable=False,
        help_text='Derived once from the event; reused for every retry',
    )

    channel = models.CharField(max_length=20)
    recipient = models.CharField(max_length=254)
    subject = models.CharField(max_length=200, null=True, blank=True)
    body = models.TextField()
    content_fingerprint = models.CharField(max_length=64, editable=False)

    notification = models.ForeignKey(
        'notifications.Notification', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='notify_outbox',
    )

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    attempts = models.PositiveIntegerField(default=0, help_text='Send attempts, all under the same key')
    polls = models.PositiveIntegerField(default=0, help_text='Status lookups after acceptance')
    next_attempt_at = models.DateTimeField(null=True, blank=True, db_index=True)

    notify_message_id = models.CharField(max_length=100, blank=True, default='')
    notify_status = models.CharField(max_length=20, blank=True, default='')
    sandbox = models.BooleanField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    last_error_code = models.CharField(max_length=64, blank=True, default='')
    last_error = models.CharField(max_length=300, blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', 'next_attempt_at'])]
        verbose_name = 'Notify outbox entry'
        verbose_name_plural = 'Notify outbox'

    def __str__(self):
        return f'{self.event_kind}:{self.event_id} via {self.channel} ({self.status})'


class DeliveryJob(models.Model):
    """Durable email dispatch intent; no automatic retry of ambiguous sends."""
    notification = models.OneToOneField("notifications.Notification", on_delete=models.CASCADE, related_name="delivery_job")
    state = models.CharField(max_length=16, default="pending", choices=[(s,s) for s in ("pending","running","sent","failed","uncertain","cancelled")])
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    class Meta:
        indexes = [models.Index(fields=["state","id"], name="delivery_job_queue_idx")]
