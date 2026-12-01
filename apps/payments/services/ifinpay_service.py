"""Hosted sandbox invoice collection through the separately installed ifinpay SDK.

No live-mode credentials, direct provider calls, wallet credit, or browser-return
settlement. A local payment is an allocation, not the engine's financial ledger.
"""
import re
import uuid
from decimal import Decimal
from urllib.parse import urlsplit
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from apps.billing.models import Invoice, Payment
from apps.payments.models.checkout import InvoiceCheckout, CheckoutEvent

CONTRACT = "1.1.0-rc.1"

class CheckoutUnavailable(Exception):
    pass

def enabled():
    return bool(getattr(settings, "IFINPAY_SANDBOX_ENABLED", False) and
                getattr(settings, "IFINPAY_SANDBOX_ISOLATED_DATABASE", False))

def get_client():
    key = getattr(settings, "IFINPAY_API_KEY", "")
    account = getattr(settings, "IFINPAY_ACCOUNT", "")
    if not enabled() or not key.startswith("sk_test_") or not re.fullmatch(r"mer_[A-Za-z0-9]{22,40}", account):
        raise CheckoutUnavailable("Sandbox checkout is not configured.")
    try:
        from ifinpay import Client, CONTRACT_VERSION
    except ImportError as exc:
        raise CheckoutUnavailable("Payment SDK is unavailable.") from exc
    if CONTRACT_VERSION != CONTRACT:
        raise CheckoutUnavailable("Payment SDK contract mismatch.")
    return Client(settings.IFINPAY_BASE_URL, key, merchant_id=account if getattr(settings, "IFINPAY_PARTNER_DELEGATION", False) else None)

def _minor(amount):
    scaled = Decimal(amount) * 100
    if not scaled.is_finite() or scaled <= 0 or scaled != scaled.to_integral_value():
        raise CheckoutUnavailable("Invalid invoice amount.")
    return int(scaled)

def _origin(value):
    parsed = urlsplit(value)
    if parsed.username or parsed.password or not parsed.hostname:
        raise CheckoutUnavailable("Invalid payment URL.")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")):
        raise CheckoutUnavailable("Secure payment URL required.")
    return (parsed.scheme, parsed.hostname, parsed.port)

def _hosted_url(value):
    if not isinstance(value, str) or len(value) > 2048 or _origin(value) != _origin(settings.IFINPAY_BASE_URL):
        raise CheckoutUnavailable("Unexpected hosted checkout origin.")
    return value

def _validate(intent, checkout):
    if (not isinstance(checkout, dict) or checkout.get("object") != "checkout"
            or checkout.get("livemode") is not False or checkout.get("reference") != intent.reference
            or type(checkout.get("amount_minor")) is not int or checkout["amount_minor"] != intent.amount_minor
            or checkout.get("currency") != intent.currency
            or not isinstance(checkout.get("id"), str) or not re.fullmatch(r"chk_[A-Za-z0-9]{22,40}", checkout["id"])
            or (intent.checkout_id and intent.checkout_id != checkout["id"])):
        raise CheckoutUnavailable("Checkout does not match the local invoice intent.")

@transaction.atomic
def _prepare(invoice_id, user):
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id, customer=user, is_active=True)
    if invoice.status not in ("pending", "partial", "overdue") or invoice.balance <= 0:
        raise CheckoutUnavailable("Invoice is not payable.")
    intent, _ = InvoiceCheckout.objects.get_or_create(invoice=invoice, defaults={"amount_minor": _minor(invoice.balance)})
    if intent.amount_minor != _minor(invoice.balance) or intent.allocation_id:
        raise CheckoutUnavailable("Invoice changed; reconciliation is required.")
    first = not intent.creation_started
    if first:
        intent.creation_started = True
        intent.state = "creating"
        intent.save(update_fields=["creation_started", "state", "updated_at"])
    return intent, first

def start_checkout(invoice_id, user):
    client = get_client()
    # Validate deployment URL before reserving the one-shot creation attempt.
    return_origin = settings.IFINPAY_RETURN_ORIGIN.rstrip("/")
    _origin(return_origin)
    if urlsplit(return_origin).path or urlsplit(return_origin).query or urlsplit(return_origin).fragment:
        raise CheckoutUnavailable("Invalid return origin.")
    intent, first = _prepare(invoice_id, user)
    if intent.checkout_id:
        checkout = client.checkout(intent.checkout_id)
    elif first:
        checkout = client.collect(amount_minor=intent.amount_minor, currency=intent.currency,
                                  reference=intent.reference, idempotency_key=intent.reference,
                                  return_url=return_origin + reverse("billing:pay", args=[invoice_id]))
    else:
        # A lost response is ambiguous. Never issue a second collection command.
        checkout = client.checkout_by_reference(intent.reference)
        if checkout is None:
            raise CheckoutUnavailable("Checkout outcome is uncertain; contact support for reconciliation.")
    _validate(intent, checkout)
    if checkout.get("status") == "succeeded":
        _apply(intent.pk, checkout)
        return None
    if checkout.get("status") not in ("open", "processing"):
        raise CheckoutUnavailable("Checkout is not open; reconciliation is required.")
    url = _hosted_url(checkout.get("url"))
    with transaction.atomic():
        locked = InvoiceCheckout.objects.select_for_update().get(pk=intent.pk)
        _validate(locked, checkout)
        if locked.allocation_id:
            return None
        locked.checkout_id = checkout["id"]
        locked.hosted_url = url
        locked.state = checkout["status"]
        locked.save(update_fields=["checkout_id", "hosted_url", "state", "updated_at"])
    return url

@transaction.atomic
def _apply(intent_id, checkout, event=None):
    """Only called with authenticated engine reads (not user-submitted data)."""
    if not enabled():
        raise CheckoutUnavailable("Sandbox mode disabled.")
    invoice_id = InvoiceCheckout.objects.values_list("invoice_id", flat=True).get(pk=intent_id)
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
    intent = InvoiceCheckout.objects.select_for_update().get(pk=intent_id)
    _validate(intent, checkout)
    if event:
        prior = CheckoutEvent.objects.filter(event_id=event["id"]).first()
        if prior:
            if prior.intent_id != intent.pk or prior.sequence != event["subject"]["sequence"]:
                raise CheckoutUnavailable("Conflicting event identity.")
            return intent
        if CheckoutEvent.objects.filter(intent=intent, sequence=event["subject"]["sequence"]).exists():
            raise CheckoutUnavailable("Conflicting event sequence.")
    if checkout.get("status") != "succeeded":
        if event:
            raise CheckoutUnavailable("Engine has not confirmed settlement.")
        return intent
    if checkout.get("amount_refunded_minor") != 0:
        raise CheckoutUnavailable("Refunded checkout requires reconciliation.")
    if intent.allocation_id:
        if intent.checkout_id != checkout["id"]:
            raise CheckoutUnavailable("Settlement conflict.")
    else:
        if not invoice.is_active or invoice.status not in ("pending", "partial", "overdue") or _minor(invoice.balance) != intent.amount_minor:
            raise CheckoutUnavailable("Invoice changed; reconciliation is required.")
        amount = Decimal(intent.amount_minor) / Decimal(100)
        allocation = Payment.objects.create(
            invoice=invoice, amount=amount, payment_method="ifinpay", status="completed",
            transaction_id=checkout["id"], payment_reference="ifinpay:" + checkout["id"],
            notes="Verified sandbox allocation; not a live payment.")
        invoice.paid_amount += amount
        invoice.update_status()
        intent.allocation = allocation
        intent.checkout_id = checkout["id"]
        intent.state = "succeeded"
        intent.save(update_fields=["allocation", "checkout_id", "state", "updated_at"])
    if event:
        CheckoutEvent.objects.create(event_id=event["id"], intent=intent, sequence=event["subject"]["sequence"], event_type=event["type"])
    return intent

def reconcile_invoice(invoice_id, user):
    client = get_client()
    intent = InvoiceCheckout.objects.get(invoice_id=invoice_id, invoice__customer=user)
    checkout = client.checkout(intent.checkout_id) if intent.checkout_id else client.checkout_by_reference(intent.reference)
    if checkout is None:
        raise CheckoutUnavailable("No confirmed checkout found.")
    return _apply(intent.pk, checkout)

def consume_event(raw, signature):
    client = get_client()
    from ifinpay import verify_webhook
    secrets = getattr(settings, "IFINPAY_WEBHOOK_SECRETS", [])
    if not secrets:
        raise CheckoutUnavailable("Webhook verifier is not configured.")
    event = verify_webhook(raw, signature, secrets)
    if event.get("livemode") is not False or event.get("account") != settings.IFINPAY_ACCOUNT:
        raise CheckoutUnavailable("Event mode or merchant mismatch.")
    if event.get("type") != "checkout.succeeded":
        return
    subject = event.get("subject", {})
    data = event.get("data", {}).get("object", {})
    reference = data.get("reference", "")
    if not isinstance(reference, str) or not reference.startswith("ifinsure-invoice-"):
        return
    try:
        intent_id = uuid.UUID(hex=reference.removeprefix("ifinsure-invoice-"))
    except ValueError as exc:
        raise CheckoutUnavailable("Invalid invoice reference.") from exc
    if (subject.get("object") != "checkout" or subject.get("id") != data.get("id")
            or type(subject.get("sequence")) is not int or subject["sequence"] <= 0
            or not isinstance(event.get("id"), str) or not re.fullmatch(r"evt_[A-Za-z0-9]{22,40}", event["id"])):
        raise CheckoutUnavailable("Malformed event subject.")
    intent = InvoiceCheckout.objects.get(pk=intent_id)
    _validate(intent, data)
    # Independent authenticated read protects against stale/replayed success events.
    checkout = client.checkout(subject["id"])
    _apply(intent.pk, checkout, event=event)
