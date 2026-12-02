"""
Delivery service for sending notifications through various channels.
"""
import logging
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger(__name__)


class DeliveryNotConfigured(Exception):
    """A channel has no provider behind it, so nothing was sent."""


class DeliveryService:
    """
    Service for delivering notifications through various channels.
    
    Supports:
    - Email: through Notify when NOTIFY_ENABLED, otherwise Django's mail backend
    - SMS: through Notify only; with Notify off it fails honestly instead of
      pretending to deliver
    - Push notifications: no provider; fails honestly
    - In-app (handled separately)

    With Notify on, email and SMS go to a durable outbox and the notification stays
    "pending" until Notify reports on it (see NotifyOutboxService). Accepted is not
    delivered.
    """
    
    def deliver(self, notification, channel, *, use_notify=True):
        """
        Deliver notification through specified channel.
        
        Args:
            notification: Notification instance
            channel: Delivery channel ('email', 'sms', 'push')
        """
        if use_notify and channel in ('email', 'sms'):
            from .notify_outbox_service import NotifyOutboxService
            if NotifyOutboxService.enabled():
                return self._queue_with_notify(notification, channel)

        delivery_methods = {
            'email': self._send_email,
            'sms': self._send_sms,
            'push': self._send_push,
            'in_app': self._mark_delivered,  # In-app is already "delivered"
        }
        
        method = delivery_methods.get(channel)
        if not method:
            logger.warning(f"Unknown delivery channel: {channel}")
            return False
        
        try:
            success = method(notification)
            
            if success:
                notification.delivery_status = 'sent' if channel == 'email' else 'delivered'
                notification.delivered_at = timezone.now()
            else:
                notification.delivery_status = 'failed'
            
            notification.save(update_fields=['delivery_status', 'delivered_at'])
            return success
            
        except DeliveryNotConfigured as exc:
            notification.delivery_status = 'failed'
            notification.delivery_error = str(exc)
            notification.save(update_fields=['delivery_status', 'delivery_error'])
            return False
        except Exception:
            logger.error("Delivery failed for notification %s", notification.id)
            notification.delivery_status = 'failed'
            notification.delivery_error = 'Delivery outcome requires review'
            notification.save(update_fields=['delivery_status', 'delivery_error'])
            return False
    
    def _queue_with_notify(self, notification, channel):
        """Hand the message to the Notify outbox. Returns True when it was queued."""
        from ..notify.contract import ValidationError
        from .notify_outbox_service import NotifyOutboxService

        recipient = notification.recipient
        if channel == 'email':
            address, subject, body = recipient.email, notification.title, notification.message
            missing = 'No email address on file for this user.'
        else:
            address, subject = getattr(recipient, 'phone', ''), None
            body = f"{notification.title}\n{notification.message}"
            missing = 'No phone number on file for this user.'
        if not address:
            notification.delivery_status = 'failed'
            notification.delivery_error = missing
            notification.save(update_fields=['delivery_status', 'delivery_error'])
            return False
        try:
            row = NotifyOutboxService().enqueue(
                event_kind='notification', event_id=notification.pk, channel=channel,
                to=address, subject=subject, body=body, notification=notification,
            )
        except ValidationError as exc:
            notification.delivery_status = 'failed'
            notification.delivery_error = str(exc)[:500]
            notification.save(update_fields=['delivery_status', 'delivery_error'])
            return False
        # Enqueue can reject invalid content immediately or return an existing row.
        # Do not overwrite an already-reported delivery outcome with pending.
        NotifyOutboxService._sync_notification(row)
        return row.status != row.STATUS_REJECTED

    def _send_email(self, notification):
        """Send notification via email."""
        recipient = notification.recipient
        
        if not recipient.email:
            logger.warning(f"No email address for user {recipient.id}")
            return False
        
        try:
            # Render email templates
            context = {
                'notification': notification,
                'recipient': recipient,
                'action_url': notification.action_url,
            }
            
            # Try to render custom template, fall back to plain text
            try:
                html_message = render_to_string(
                    'emails/notification.html',
                    context
                )
            except:
                html_message = None
            
            subject = notification.title
            plain_message = notification.message
            
            from_email = getattr(
                settings,
                'DEFAULT_FROM_EMAIL',
                'noreply@ifinsure.com'
            )
            
            accepted = send_mail(
                subject=subject,
                message=plain_message,
                from_email=from_email,
                recipient_list=[recipient.email],
                html_message=html_message,
                fail_silently=False,
            )
            
            return accepted == 1
            
        except Exception:
            logger.error("Email send failed for notification %s", notification.id)
            raise
    
    def _send_sms(self, notification):
        """No SMS provider is wired in apart from Notify, so say so rather than pretend."""
        raise DeliveryNotConfigured(
            'SMS needs a provider. Enable Notify (NOTIFY_ENABLED) to send SMS; nothing was sent.'
        )

    def _send_push(self, notification):
        """No push provider is configured; nothing was sent."""
        raise DeliveryNotConfigured('No push provider is configured; nothing was sent.')

    def _mark_delivered(self, notification):
        """Mark in-app notification as delivered."""
        # In-app notifications are considered delivered immediately
        return True
    
    def send_digest(self, user, notifications):
        """
        Send a digest email with multiple notifications.
        
        Args:
            user: Recipient user
            notifications: List of notifications to include
        """
        if not notifications:
            return False
        
        if not user.email:
            return False
        
        try:
            context = {
                'user': user,
                'notifications': notifications,
                'count': len(notifications),
            }
            
            html_message = render_to_string(
                'emails/notification_digest.html',
                context
            )
            
            subject = f"You have {len(notifications)} new notifications"
            
            send_mail(
                subject=subject,
                message=f"You have {len(notifications)} new notifications. View them in the app.",
                from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@ifinsure.com'),
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=False,
            )
            
            return True
            
        except Exception as e:
            logger.error(f"Digest email failed for user {user.id}: {e}")
            return False
