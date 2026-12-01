from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from decimal import Decimal
from apps.billing.models import Invoice
from apps.billing.services import BillingService
from apps.payments.services import PaymentService
from apps.wallets.models import Wallet
from apps.wallets.services import WalletService

class LegacyFinancialSafetyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="finance@example.test", password="test-pass-123")
        self.invoice = Invoice.objects.create(customer=self.user, amount=Decimal("100.00"), due_date=timezone.now().date())
        self.wallet, _ = Wallet.objects.get_or_create(user=self.user)

    def test_customer_cannot_self_settle(self):
        with self.assertRaises(ValueError):
            BillingService(user=self.user).record_payment(self.invoice, Decimal("100"), "cash")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.paid_amount, 0)

    def test_wallet_balance_cannot_be_fabricated(self):
        with self.assertRaises(ValueError):
            self.wallet.credit(Decimal("100"))
        with self.assertRaises(ValueError):
            WalletService(user=self.user).deposit(self.wallet, Decimal("100"))
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, 0)

    def test_legacy_payment_signal_cannot_settle(self):
        with self.assertRaises(ValueError):
            PaymentService(user=self.user).complete_payment(None, "fake")
