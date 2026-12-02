"""Hands notifications to Notify through a durable outbox, honestly.

What this guarantees, and what it does not:

* The idempotency key is derived once from the business event and reused for every
  retry. No code path mints a new key because a call failed.
* A timeout, dropped connection or malformed success is *uncertain*, not failure:
  the row stays pending and the identical request is repeated later.
* Content is never edited after creation. A row whose stored content no longer matches
  its fingerprint is parked, not sent.
* Accepted is not delivered. ``notify_status`` is whatever Notify last reported;
  ``sent`` and ``unknown`` are shown as such, never as failure and never resent.
* Nothing here proves a real message reached a person: Notify's live-provider
  certification is an upstream gate, and the SDK this follows is sandbox-verified only.
"""
import hashlib
import json
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import NotifyOutbox
from ..notify import client as notify_client
from ..notify.config import client_from_settings
from ..notify.contract import CHANNELS, Notification, ValidationError, derive_key

logger = logging.getLogger(__name__)

LEASE = timedelta(minutes=2)       # a crashed worker's rows become due again after this
MAX_BACKOFF = 3600
MAX_POLLS = 20                     # then the last honest status stays visible


class ContentChanged(Exception):
    """The same business event was enqueued again with different content.

    Notify would answer 409. Changed content is a new event, with a new identity."""


def normalize_phone(raw, default_country_code=None):
    """Local numbers such as ``0712 345 678`` become E.164; anything unclear is left
    unchanged so validation refuses it. It never guesses a country."""
    text = re.sub(r"[\s().-]", "", raw or "")
    if text.startswith("+"):
        return text
    if text.startswith("00"):
        return "+" + text[2:]
    if default_country_code and text.startswith("0"):
        return "+" + default_country_code + text[1:]
    return text


def _fingerprint(notification):
    try:
        return notification.fingerprint()
    except ValidationError:
        raw = json.dumps([notification.channel, notification.to, notification.subject, notification.body])
        return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _backoff(count, floor=30):
    return timedelta(seconds=min(floor * 2 ** max(count - 1, 0), MAX_BACKOFF))


class NotifyOutboxService:
    def __init__(self, client=None):
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = client_from_settings()
        return self._client

    @staticmethod
    def enabled():
        return bool(getattr(settings, "NOTIFY_ENABLED", False))

    # -- writing ------------------------------------------------------------

    def enqueue(self, event_kind, event_id, channel, to, subject, body, notification=None):
        """Record the intent to notify. Call it in the same transaction as the change
        that caused it. Returns the row; enqueueing the same event again is a no-op."""
        if channel not in CHANNELS:
            raise ValidationError(f"{channel!r} is not a Notify channel")
        to = (to or "").strip()
        if channel in ("sms", "whatsapp"):
            to = normalize_phone(to, getattr(settings, "NOTIFY_DEFAULT_COUNTRY_CODE", ""))
        message = Notification(channel, to, subject, body or "")
        fingerprint = _fingerprint(message)
        key = derive_key(settings.NOTIFY_NAMESPACE, [event_kind, str(event_id), channel, to])

        existing = NotifyOutbox.objects.filter(idempotency_key=key).first()
        if existing is None:
            try:
                with transaction.atomic():
                    row = NotifyOutbox.objects.create(
                        event_kind=event_kind, event_id=str(event_id), idempotency_key=key,
                        channel=channel, recipient=to[:254], subject=subject, body=body or "",
                        content_fingerprint=fingerprint, notification=notification,
                        next_attempt_at=timezone.now(),
                    )
            except IntegrityError:  # lost a race for the same event
                existing = NotifyOutbox.objects.get(idempotency_key=key)
            else:
                try:
                    message.validate()
                except ValidationError as exc:
                    self._finish(row, NotifyOutbox.STATUS_REJECTED, "validation_error", str(exc))
                return row
        if existing.content_fingerprint != fingerprint:
            raise ContentChanged(f"{event_kind}:{event_id} was already enqueued with different content")
        return existing

    # -- running ------------------------------------------------------------

    def run_due(self, limit=50):
        """Send what is due, then look up what Notify has accepted. Returns counts."""
        counts = {"sent": 0, "accepted": 0, "retry": 0, "rejected": 0, "parked": 0, "polled": 0}
        for row_id, was_accepted in self._claim_due(limit):
            row = NotifyOutbox.objects.get(pk=row_id)
            before = row.status
            (self.poll if was_accepted else self.send)(row)
            row.refresh_from_db()
            counts["polled" if was_accepted else "sent"] += 1
            if row.status == NotifyOutbox.STATUS_ACCEPTED and not was_accepted:
                counts["accepted"] += 1
            elif row.status == NotifyOutbox.STATUS_PENDING:
                counts["retry"] += 1
            elif row.status in (NotifyOutbox.STATUS_REJECTED, NotifyOutbox.STATUS_PARKED) and row.status != before:
                counts["rejected" if row.status == NotifyOutbox.STATUS_REJECTED else "parked"] += 1
        return counts

    def _claim_due(self, limit):
        """Lease due rows so concurrent workers skip them; no lock is held during network I/O."""
        now = timezone.now()
        claimed = []
        with transaction.atomic():
            rows = (
                NotifyOutbox.objects.select_for_update(skip_locked=True)
                .filter(is_active=True, next_attempt_at__lte=now, finished_at__isnull=True,
                        status__in=[NotifyOutbox.STATUS_PENDING, NotifyOutbox.STATUS_ACCEPTED])
                .order_by("next_attempt_at")[:limit]
            )
            for row in list(rows):
                claimed.append((row.pk, row.status == NotifyOutbox.STATUS_ACCEPTED))
                NotifyOutbox.objects.filter(pk=row.pk).update(next_attempt_at=now + LEASE)
        return claimed

    def send(self, row):
        """One send attempt under the row's own key."""
        message = Notification(row.channel, row.recipient, row.subject, row.body)
        if _fingerprint(message) != row.content_fingerprint:
            return self._finish(row, NotifyOutbox.STATUS_PARKED, "content_changed",
                                "stored content no longer matches its fingerprint; not sent")
        row.attempts += 1
        row.save(update_fields=["attempts", "updated_at"])  # counted even if we crash mid-call
        try:
            accepted = self.client.send(message, row.idempotency_key)
        except notify_client.SandboxMismatch as exc:
            # The message WAS accepted; keep its id so it is not lost, and flag it.
            self._accepted(row, exc.message_id, "", exc.actual)
            row.last_error_code, row.last_error = exc.code, str(exc)[:300]
            row.save(update_fields=["last_error_code", "last_error", "updated_at"])
            logger.error("Notify sandbox mismatch for outbox %s", row.pk)
            return
        except notify_client.IdempotencyConflict:
            return self._finish(row, NotifyOutbox.STATUS_PARKED, "idempotency_conflict",
                                "this key was already used with different content")
        except notify_client.Rejected as exc:
            return self._finish(row, NotifyOutbox.STATUS_REJECTED, exc.error_code, str(exc)[:300])
        except ValidationError as exc:
            return self._finish(row, NotifyOutbox.STATUS_REJECTED, "validation_error", str(exc))
        except notify_client.NotifyError as exc:
            if exc.retry_same_key:
                return self._retry_later(row, exc)
            return self._finish(row, NotifyOutbox.STATUS_PARKED, exc.code, str(exc)[:300])
        self._accepted(row, accepted.message.id, accepted.message.status, accepted.message.sandbox)

    def poll(self, row):
        """Look up what Notify reports for an accepted message. Never resends."""
        try:
            detail = self.client.get(row.notify_message_id)
        except notify_client.NotFound:
            return self._finish(row, NotifyOutbox.STATUS_PARKED, "notify_message_missing",
                                "Notify no longer knows this message id")
        except notify_client.SandboxMismatch as exc:
            row.last_error_code, row.last_error = exc.code, str(exc)[:300]
            row.polls += 1
            row.next_attempt_at = None
            row.save(update_fields=["last_error_code", "last_error", "polls", "next_attempt_at", "updated_at"])
            return
        except notify_client.NotifyError as exc:
            if exc.retry_same_key or isinstance(exc, notify_client.Protocol):
                row.polls += 1
                row.last_error_code, row.last_error = exc.code, str(exc)[:300]
                row.next_attempt_at = timezone.now() + _backoff(row.polls)
                row.save(update_fields=["polls", "last_error_code", "last_error", "next_attempt_at", "updated_at"])
                return
            return self._finish(row, NotifyOutbox.STATUS_PARKED, exc.code, str(exc)[:300])
        message = detail.message
        row.notify_status = message.status
        row.sandbox = message.sandbox
        row.polls += 1
        row.last_error_code = row.last_error = ""
        if message.is_terminal:
            row.finished_at = timezone.now()
            row.next_attempt_at = None
        elif row.polls >= MAX_POLLS:
            row.next_attempt_at = None  # the last honest status stays visible
        else:
            row.next_attempt_at = timezone.now() + _backoff(row.polls)
        row.save(update_fields=["notify_status", "sandbox", "polls", "last_error_code", "last_error",
                                "finished_at", "next_attempt_at", "updated_at"])
        self._sync_notification(row)

    # -- state changes ------------------------------------------------------

    def _accepted(self, row, message_id, status, sandbox):
        row.status = NotifyOutbox.STATUS_ACCEPTED
        row.notify_message_id = message_id
        row.notify_status = status
        row.sandbox = sandbox
        row.accepted_at = timezone.now()
        row.last_error_code = row.last_error = ""
        row.next_attempt_at = timezone.now() + _backoff(1)
        row.save(update_fields=["status", "notify_message_id", "notify_status", "sandbox", "accepted_at",
                                "last_error_code", "last_error", "next_attempt_at", "updated_at"])
        self._sync_notification(row)

    def _retry_later(self, row, exc):
        """Same key, same content, later. Never a new key."""
        row.last_error_code, row.last_error = exc.code, str(exc)[:300]
        if row.attempts >= settings.NOTIFY_MAX_ATTEMPTS:
            return self._finish(row, NotifyOutbox.STATUS_PARKED, "retries_exhausted",
                                f"gave up after {row.attempts} attempts; last: {exc.code}")
        delay = _backoff(row.attempts)
        retry_after = getattr(exc, "retry_after", None)
        if retry_after:
            delay = max(delay, timedelta(seconds=retry_after))
        row.next_attempt_at = timezone.now() + delay
        row.save(update_fields=["last_error_code", "last_error", "next_attempt_at", "updated_at"])

    def _finish(self, row, status, code, message):
        row.status = status
        row.last_error_code, row.last_error = code, message[:300]
        row.finished_at = timezone.now() if status == NotifyOutbox.STATUS_REJECTED else row.finished_at
        row.next_attempt_at = None
        row.save(update_fields=["status", "last_error_code", "last_error", "finished_at",
                                "next_attempt_at", "updated_at"])
        self._sync_notification(row)

    @staticmethod
    def _sync_notification(row):
        """Keep the user-facing Notification's delivery status honest."""
        target = row.notification
        if target is None:
            return
        if row.status == NotifyOutbox.STATUS_REJECTED or row.notify_status in ("failed", "dead_letter"):
            target.delivery_status, target.delivery_error = "failed", (row.last_error or f"Notify: {row.notify_status}")[:500]
        elif row.notify_status == "delivered":
            target.delivery_status, target.delivered_at, target.delivery_error = "delivered", timezone.now(), ""
        elif row.notify_status in ("sent", "unknown"):
            target.delivery_status = "sent"  # handed to a provider; delivery not confirmed
        else:
            target.delivery_status = "pending"
        target.save(update_fields=["delivery_status", "delivered_at", "delivery_error"])
