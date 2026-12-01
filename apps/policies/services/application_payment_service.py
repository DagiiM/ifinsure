"""Prepare application invoices and derive payment status from verified allocation."""
from decimal import Decimal
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from apps.billing.models import Invoice
from apps.core.services.base import BaseService, service_action
from apps.policies.models import Policy, PolicyApplication
from apps.payments.models.checkout import InvoiceCheckout

class ApplicationPaymentService(BaseService):
    model = PolicyApplication

    def calculate_application_payment(self, application):
        product = application.product
        if product.application_payment_mode not in ("none", "convenience_only", "full"):
            raise ValueError("Unknown application payment configuration.")
        _, amounts = product.get_application_payment_amount(application.calculated_premium)
        fee = Decimal(amounts["convenience_fee"]).quantize(Decimal("0.01"))
        premium = Decimal(amounts["premium"]).quantize(Decimal("0.01"))
        if min(fee, premium) < 0 or fee + premium >= Decimal("10000000000"):
            raise ValueError("Invalid application payment configuration.")
        return {"required": fee + premium > 0, "total_amount": fee + premium,
                "convenience_fee": fee, "premium_amount": premium,
                "payment_mode": product.application_payment_mode}

    def _owned_draft(self, application):
        user = self._current_user
        if not user or not user.is_authenticated or not user.is_active:
            raise PermissionDenied
        app = PolicyApplication.objects.select_for_update().get(pk=application.pk, is_active=True)
        if app.applicant_id != user.pk:
            raise PermissionDenied
        if app.status != "draft":
            raise ValueError("Only draft applications can be prepared.")
        return app

    @transaction.atomic
    def prepare_application(self, application):
        from apps.policies.services.policy_service import PolicyService
        app = self._owned_draft(application)
        product = app.product
        if not product.is_active or not product.provider.is_active:
            raise ValueError("Product is no longer available.")
        if (app.requested_coverage <= 0 or app.requested_coverage < product.min_sum_insured
                or (product.max_sum_insured is not None and app.requested_coverage > product.max_sum_insured)):
            raise ValueError("Requested coverage is outside product limits.")
        if not product.min_term_months <= app.requested_term_months <= product.max_term_months:
            raise ValueError("Requested term is outside product limits.")
        if app.payment_frequency not in dict(Policy.PAYMENT_FREQUENCY_CHOICES):
            raise ValueError("Invalid payment frequency.")
        premium = PolicyService(user=self._current_user).calculate_premium(app)
        if (not premium.is_finite() or premium <= 0 or premium >= Decimal("10000000000")
                or premium < product.min_premium or (product.max_premium is not None and premium > product.max_premium)):
            raise ValueError("Premium is outside configured limits; contact an agent.")
        existing = Invoice.objects.filter(application=app).first()
        if existing:
            # Freeze quote inputs after invoicing: do not silently reprice a payable invoice.
            if app.calculated_premium != premium:
                raise ValueError("Product pricing changed; request reconciliation.")
        app.calculated_premium = premium
        info = self.calculate_application_payment(app)
        if existing and (existing.amount != info["total_amount"] or existing.customer_id != app.applicant_id
                         or app.convenience_fee_amount != info["convenience_fee"]
                         or app.premium_amount != info["premium_amount"]):
            raise ValueError("Application pricing changed; request reconciliation.")
        if not existing and app.amount_paid:
            raise ValueError("Historical payment requires reconciliation.")
        app.convenience_fee_amount = info["convenience_fee"]
        app.premium_amount = info["premium_amount"]
        app.total_payment_due = info["total_amount"]
        app.payment_status = "pending" if info["required"] else "not_required"
        if info["required"]:
            existing, _ = Invoice.objects.get_or_create(
                application=app, defaults={"customer": app.applicant,
                    "invoice_number": f"APPFEE-{app.pk}", "amount": info["total_amount"],
                    "due_date": timezone.localdate() + timezone.timedelta(days=14),
                    "description": f"Application charges: {app.application_number}"})
            intent = self.verified_intent(app, existing)
            if intent:
                app.payment_status = "paid"
                app.amount_paid = existing.amount
                app.payment_reference = intent.checkout_id
                app.paid_at = intent.updated_at
        app.save(update_fields=["calculated_premium", "convenience_fee_amount", "premium_amount",
                                "total_payment_due", "payment_status", "amount_paid", "payment_reference", "paid_at", "updated_at"])
        return app, existing

    def verified_intent(self, app, invoice=None):
        from apps.payments.services.ifinpay_service import enabled
        if not enabled():
            return None
        invoice = invoice or Invoice.objects.filter(application=app).first()
        if (not invoice or not invoice.is_active or invoice.customer_id != app.applicant_id
                or invoice.status != "paid" or invoice.amount != app.total_payment_due
                or invoice.paid_amount != invoice.amount):
            return None
        return InvoiceCheckout.objects.filter(invoice=invoice, state="succeeded",
            checkout_id__isnull=False, allocation__invoice=invoice, allocation__status="completed",
            allocation__payment_method="ifinpay", allocation__amount=invoice.amount,
            amount_minor=int(invoice.amount * 100), currency="KES").first()

    def setup_application_payment(self, application):
        return self.prepare_application(application)[0]

    def record_payment(self, application, amount, reference=None):
        raise ValueError("Direct payment recording is disabled; use verified invoice checkout.")

    def can_submit_application(self, application):
        if application.total_payment_due == 0 and application.payment_status == "not_required":
            return True, "No payment required."
        if self.verified_intent(application):
            return True, "Verified sandbox payment complete."
        return False, "Verified application payment required."

    def get_payment_summary(self, application):
        return {"convenience_fee": application.convenience_fee_amount,
                "premium_amount": application.premium_amount, "total_due": application.total_payment_due,
                "amount_paid": application.amount_paid, "balance": application.total_payment_due - application.amount_paid,
                "status": application.payment_status, "status_display": application.get_payment_status_display(),
                "is_paid": bool(self.verified_intent(application)), "reference": application.payment_reference,
                "paid_at": application.paid_at}
