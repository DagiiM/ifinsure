"""Query budgets and PostgreSQL concurrency invariants (no external funds)."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.core.cache import cache
from django.test import RequestFactory
from apps.core.context_processors import notifications_context
from apps.notifications.models import Notification
from django.utils import timezone
from apps.billing.models import Invoice, Payment
from apps.payments.models.checkout import InvoiceCheckout, CheckoutEvent
from apps.payments.services import ifinpay_service
from apps.crm.models import InsuranceProvider, InsuranceProduct
from apps.policies.models import Policy

@override_settings(ALLOWED_HOSTS=["testserver"])
class QueryBudgetTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="perf@example.test")
        other = get_user_model().objects.create_user(email="perf-other@example.test")
        provider = InsuranceProvider.objects.create(name="Performance insurer", code="PERF")
        product = InsuranceProduct.objects.create(provider=provider, name="Synthetic product", code="PERF")
        today = timezone.localdate()
        for i in range(6):
            policy = Policy.objects.create(customer=self.user, product=product,
                status="active", start_date=today, end_date=today + timezone.timedelta(days=30),
                premium_amount=100, coverage_amount=1000)
            Invoice.objects.create(customer=self.user, policy=policy, amount=100, due_date=today)
        Invoice.objects.create(customer=other, amount=99999, due_date=today)
        self.client.force_login(self.user)

    def test_customer_dashboard_query_budget(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/customer/")
            self.assertEqual(response.status_code, 200)
        print("PERF_QUERY dashboard", len(queries))
        self.assertLessEqual(len(queries), 8)
        self.assertEqual(response.context["total_due"], Decimal("600"))
        self.assertEqual(response.context["policy_count"], 6)
        self.assertEqual(response.context["total_coverage"], Decimal("6000"))

    def test_billing_query_budget(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/billing/")
            self.assertEqual(response.status_code, 200)
        print("PERF_QUERY billing", len(queries))
        self.assertLessEqual(len(queries), 8)
        self.assertEqual(response.context["total_due"], Decimal("600"))

    def test_compact_api_is_private_and_fresh(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/api/v1/customer/summary/")
        print("PERF_QUERY api_summary", len(queries))
        self.assertLessEqual(len(queries), 3)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_due"], "600.00")
        self.assertEqual(response.json()["policy_count"], 6)
        self.assertEqual(response.json()["total_coverage"], "6000.00")
        Invoice.objects.filter(customer=self.user).update(paid_amount=Decimal('25.00'))
        self.assertEqual(self.client.get('/api/v1/customer/summary/').json()['total_due'], '450.00')
        Invoice.objects.filter(customer=self.user).update(paid_amount=Decimal('0.00'))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(len(self.client.get("/api/v1/customer/invoices/").json()["items"]), 6)
        other = get_user_model().objects.get(email="perf-other@example.test")
        self.client.force_login(other)
        self.assertEqual(self.client.get("/api/v1/customer/summary/").json()["total_due"], "99999.00")
        self.assertEqual(len(self.client.get("/api/v1/customer/invoices/").json()["items"]), 1)
        self.assertEqual(self.client.get("/api/v1/customer/policies/?before=invalid").status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get("/api/v1/customer/summary/").status_code, 401)

    def test_revoked_database_session_cannot_read(self):
        from django.contrib.sessions.models import Session
        self.assertEqual(self.client.get("/api/v1/customer/summary/").status_code, 200)
        Session.objects.filter(session_key=self.client.session.session_key).delete()
        self.assertEqual(self.client.get("/api/v1/customer/summary/").status_code, 401)

    def test_compact_api_empty_and_archived(self):
        Invoice.objects.filter(customer=self.user).update(is_active=False)
        Policy.objects.filter(customer=self.user).update(is_active=False)
        summary = self.client.get("/api/v1/customer/summary/").json()
        self.assertEqual(summary["total_due"], "0.00")
        self.assertEqual(summary["total_coverage"], "0.00")
        self.assertEqual(summary["policy_count"], 0)
        self.assertEqual(self.client.get("/api/v1/customer/invoices/").json()["items"], [])

    @override_settings(UI_BADGE_CACHE_SECONDS=5)
    def test_badge_cache_isolated_by_recipient(self):
        cache.clear()
        self.addCleanup(cache.clear)
        other = get_user_model().objects.get(email="perf-other@example.test")
        Notification.objects.create(recipient=self.user, title="Private", message="Private")
        request = RequestFactory().get("/customer/")
        request.user = self.user
        self.assertEqual(notifications_context(request)["unread_notifications_count"], 1)
        request.user = other
        self.assertEqual(notifications_context(request)["unread_notifications_count"], 0)
        request.user = self.user
        with self.assertNumQueries(0):
            self.assertEqual(notifications_context(request)["unread_notifications_count"], 1)

@override_settings(IFINPAY_SANDBOX_ENABLED=True, IFINPAY_SANDBOX_ISOLATED_DATABASE=True)
class ConcurrentSettlementTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_eight_duplicate_settlement_events_allocate_once(self):
        user = get_user_model().objects.create_user(email="race@example.test")
        invoice = Invoice.objects.create(customer=user, amount=Decimal("100.00"), due_date=timezone.localdate())
        intent = InvoiceCheckout.objects.create(invoice=invoice, amount_minor=10000)
        data = {"id": "chk_" + "A"*24, "object": "checkout", "reference": intent.reference,
                "currency": "KES", "amount_minor": 10000, "livemode": False,
                "amount_refunded_minor": 0, "status": "succeeded"}
        event = {"id": "evt_" + "B"*24, "type": "checkout.succeeded", "subject": {"sequence": 1}}
        barrier = Barrier(8)
        def settle(_):
            try:
                barrier.wait(timeout=15)
                return ifinpay_service._apply(intent.pk, data, event=event).allocation_id
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=8) as pool:
            allocations = list(pool.map(settle, range(8)))
        invoice.refresh_from_db()
        self.assertEqual(invoice.paid_amount, Decimal("100.00"))
        self.assertEqual(len(set(allocations)), 1)
        self.assertEqual(Payment.objects.filter(invoice=invoice).count(), 1)
        self.assertEqual(CheckoutEvent.objects.filter(intent=intent).count(), 1)


class ConcurrentReferenceTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_independent_invoices_receive_distinct_period_numbers(self):
        user = get_user_model().objects.create_user(email="number-race@example.test")
        prefix = "INV-" + timezone.now().strftime("%Y%m")
        Invoice.objects.create(customer=user, amount=100, due_date=timezone.localdate(),
                               invoice_number=prefix+"-99999", is_active=False)
        barrier = Barrier(8)
        def create(_):
            try:
                barrier.wait(timeout=15)
                return Invoice.objects.create(customer_id=user.pk, amount=100,
                    due_date=timezone.localdate()).invoice_number
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=8) as pool:
            numbers = list(pool.map(create,range(8)))
        self.assertEqual(len(set(numbers)),8)
        self.assertEqual(sorted(int(n.rsplit("-",1)[1]) for n in numbers),list(range(100000,100008)))
