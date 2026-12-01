from decimal import Decimal
from unittest.mock import Mock, patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from apps.billing.models import Invoice, Payment
from apps.payments.models.checkout import InvoiceCheckout
from apps.payments.services import ifinpay_service as service

@override_settings(IFINPAY_SANDBOX_ENABLED=True, IFINPAY_SANDBOX_ISOLATED_DATABASE=True,
                   IFINPAY_BASE_URL="https://pay.example.test", IFINPAY_RETURN_ORIGIN="https://insurance.example.test")
class CheckoutAllocationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="checkout@example.test", password="test-pass-123")
        self.invoice = Invoice.objects.create(customer=self.user, amount=Decimal("100.00"), due_date=timezone.now().date())
        self.intent = InvoiceCheckout.objects.create(invoice=self.invoice, amount_minor=10000)
        self.checkout = {"id": "chk_" + "A"*24, "object": "checkout", "reference": self.intent.reference,
                         "currency": "KES", "amount_minor": 10000, "livemode": False,
                         "amount_refunded_minor": 0, "status": "succeeded", "url": "https://pay.example.test/c/test"}
    def test_verified_allocation_once(self):
        client = Mock()
        client.checkout_by_reference.return_value = self.checkout
        client.checkout.return_value = self.checkout
        with patch.object(service, "get_client", return_value=client):
            service.reconcile_invoice(self.invoice.pk, self.user)
            service.reconcile_invoice(self.invoice.pk, self.user)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.paid_amount, Decimal("100.00"))
        self.assertEqual(self.invoice.status, "paid")
        self.assertEqual(Payment.objects.filter(invoice=self.invoice).count(), 1)
    def test_wrong_amount_mode_and_reference_rejected(self):
        for changed in ({"amount_minor": 500}, {"livemode": True}, {"reference": "wrong"}, {"amount_refunded_minor": 1}):
            client = Mock()
            client.checkout_by_reference.return_value = {**self.checkout, **changed}
            with patch.object(service, "get_client", return_value=client):
                with self.assertRaises(service.CheckoutUnavailable):
                    service.reconcile_invoice(self.invoice.pk, self.user)
        self.assertFalse(Payment.objects.filter(invoice=self.invoice).exists())
    def test_unknown_outcome_never_creates_second_checkout(self):
        client = Mock()
        client.collect.side_effect = TimeoutError()
        client.checkout_by_reference.return_value = None
        with patch.object(service, "get_client", return_value=client):
            with self.assertRaises(TimeoutError):
                service.start_checkout(self.invoice.pk, self.user)
            with self.assertRaises(service.CheckoutUnavailable):
                service.start_checkout(self.invoice.pk, self.user)
        self.assertEqual(client.collect.call_count, 1)
    def test_owner_scope(self):
        other = get_user_model().objects.create_user(email="checkout-other@example.test", password="test-pass-123")
        with patch.object(service, "get_client"):
            with self.assertRaises(InvoiceCheckout.DoesNotExist):
                service.reconcile_invoice(self.invoice.pk, other)
    @override_settings(IFINPAY_SANDBOX_ISOLATED_DATABASE=False)
    def test_disabled_without_isolation(self):
        with self.assertRaises(service.CheckoutUnavailable):
            service.get_client()
