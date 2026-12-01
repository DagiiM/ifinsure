from decimal import Decimal
from unittest.mock import Mock, patch
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.utils import timezone
from apps.crm.models import InsuranceProvider, InsuranceProduct
from apps.policies.models import PolicyApplication
from apps.policies.services import PolicyService, ApplicationPaymentService
from apps.claims.services import ClaimService
from apps.payments.models.checkout import InvoiceCheckout
from apps.payments.services import ifinpay_service

@override_settings(IFINPAY_SANDBOX_ENABLED=True, IFINPAY_SANDBOX_ISOLATED_DATABASE=True)
class InsuranceLifecycleTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.customer = User.objects.create_user(email="customer@example.test", password="test-pass-123")
        self.agent = User.objects.create_user(email="agent@example.test", password="test-pass-123", user_type="agent")
        self.other = User.objects.create_user(email="other@example.test", password="test-pass-123", user_type="agent")
        provider = InsuranceProvider.objects.create(name="Test insurer", code="TEST")
        self.product = InsuranceProduct.objects.create(provider=provider, name="Test policy", code="TEST-POL",
            base_premium=Decimal("2000"), min_sum_insured=Decimal("10000"), application_payment_mode="convenience_only",
            convenience_fee=Decimal("500"), premium_type="fixed")
        self.app = PolicyApplication.objects.create(applicant=self.customer, product=self.product,
            requested_coverage=Decimal("10000"), requested_term_months=12, payment_frequency="annual")
        self.pay = ApplicationPaymentService(user=self.customer)
        self.service = PolicyService(user=self.customer)

    def test_payment_required_then_verified_then_approved_pending_activation(self):
        app, invoice = self.pay.prepare_application(self.app)
        self.assertEqual(invoice.amount, Decimal("500"))
        self.assertEqual(self.pay.prepare_application(self.app)[1].pk, invoice.pk)
        with self.assertRaises(ValueError):
            self.service.submit_application(app)
        intent = InvoiceCheckout.objects.create(invoice=invoice, amount_minor=50000)
        response = {"id": "chk_" + "A"*24, "object": "checkout", "reference": intent.reference,
                    "currency": "KES", "amount_minor": 50000, "livemode": False, "amount_refunded_minor": 0, "status": "succeeded"}
        client = Mock()
        client.checkout_by_reference.return_value = response
        with patch.object(ifinpay_service, "get_client", return_value=client):
            ifinpay_service.reconcile_invoice(invoice.pk, self.customer)
        app = self.service.submit_application(app)
        self.assertEqual(app.status, "submitted")
        self.assertEqual(app.payment_status, "paid")
        policy = PolicyService(user=self.agent).approve_application(app)
        self.assertEqual(policy.status, "pending")
        with self.assertRaises(ValueError):
            PolicyService(user=self.agent).approve_application(app)

    def test_ownership_and_legacy_recording_blocked(self):
        with self.assertRaises(PermissionDenied):
            ApplicationPaymentService(user=self.other).prepare_application(self.app)
        with self.assertRaises(ValueError):
            self.pay.record_payment(self.app, 500, "unverified")

    def test_claim_review_and_payment_gate(self):
        self.product.application_payment_mode = "none"
        self.product.save(update_fields=["application_payment_mode"])
        app = self.service.submit_application(self.app)
        policy = PolicyService(user=self.agent).approve_application(app)
        claim_service = ClaimService(user=self.customer)
        today = timezone.localdate()
        with self.assertRaises(ValueError):
            claim_service.create_claim(self.customer, policy, today, "Loss", Decimal("100"))
        # Simulate external issuer confirmation for the claim fixture only.
        policy.status = "active"
        policy.save(update_fields=["status"])
        claim = claim_service.create_claim(self.customer, policy, today, "Loss", Decimal("100"))
        claim = claim_service.submit_claim(claim)
        claim.refresh_from_db()
        self.assertEqual(claim.status, "submitted")
        self.assertEqual(claim.status_history.count(), 1)
        reviewer = ClaimService(user=self.agent)
        claim = reviewer.assign_adjuster(claim, self.agent)
        with self.assertRaises(PermissionDenied):
            ClaimService(user=self.other).approve_claim(claim, Decimal("100"))
        claim = reviewer.approve_claim(claim, Decimal("100"))
        claim.refresh_from_db()
        self.assertEqual(claim.status, "approved")
        with self.assertRaises(ValueError):
            reviewer.mark_paid(claim, Decimal("100"))
