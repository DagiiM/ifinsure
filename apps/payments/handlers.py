"""
Signal handlers for payment events.
Handles cross-app communication when payments are processed.
"""
from django.dispatch import receiver
from apps.payments.signals import payment_completed, payment_failed


@receiver(payment_completed)
def handle_payment_completed(sender, payment, **kwargs):
    """Do not create a local stored-money liability from a legacy signal."""
    raise ValueError("Legacy settlement is disabled pending verified ifinpay integration.")


@receiver(payment_failed)
def handle_payment_failed(sender, payment, error=None, **kwargs):
    """
    Handle failed payment.
    Could send notifications, log errors, etc.
    """
    import logging
    logger = logging.getLogger(__name__)
    logger.warning(f"Payment failed: {payment.reference} - {error}")
