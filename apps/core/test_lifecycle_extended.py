"""Rules around the money-and-decision flows: who may decide, what each state allows,
and what a person must never be able to see or do to someone else's records.

These complement test_insurance_lifecycle.py (payment-gated approval, claim happy path)
with the refusals and edge cases around it."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.billing.models import Invoice
from apps.billing.services import BillingService
from apps.claims.models import Claim
from apps.claims.services import ClaimService
from apps.crm.models import InsuranceProduct, InsuranceProvider
from apps.policies.models import Policy, PolicyApplication
from apps.policies.services import PolicyService

User = get_user_model()


def user(email, kind="customer", **kw):
    return User.objects.create_user(email=email, password="test-pass-123", user_type=kind, **kw)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = user("cust@example.test")
        cls.stranger = user("stranger@example.test")
        cls.agent = user("agent@example.test", "agent")
        cls.other_agent = user("agent2@example.test", "agent")
        cls.staff = user("staff@example.test", "staff", is_staff=True)
        provider = InsuranceProvider.objects.create(name="Example insurer", code="EX")
        cls.product = InsuranceProduct.objects.create(
            provider=provider, name="Cover", code="EX-1", base_premium=Decimal("2000"),
            min_sum_insured=Decimal("10000"), application_payment_mode="none", premium_type="fixed",
        )

    def application(self, applicant=None, **kw):
        kw.setdefault("requested_coverage", Decimal("10000"))
        kw.setdefault("requested_term_months", 12)
        kw.setdefault("payment_frequency", "annual")
        return PolicyApplication.objects.create(applicant=applicant or self.customer, product=self.product, **kw)

    def submitted(self, applicant=None):
        return PolicyService(user=applicant or self.customer).submit_application(self.application(applicant))

    def active_policy(self):
        policy = PolicyService(user=self.agent).approve_application(self.submitted())
        policy.status = "active"  # issuer confirmation happens outside this system
        policy.save(update_fields=["status"])
        return policy

    def submitted_claim(self, amount="1000"):
        policy = self.active_policy()
        service = ClaimService(user=self.customer)
        claim = service.create_claim(self.customer, policy, timezone.localdate(), "Loss", Decimal(amount))
        return service.submit_claim(claim)


class ApplicationDecisionTests(Base):
    def test_submit_stamps_time_and_status(self):
        app = self.submitted()
        self.assertEqual(app.status, "submitted")
        self.assertIsNotNone(app.submitted_at)

    def test_a_customer_cannot_decide_applications(self):
        app = self.submitted()
        for action in (lambda: PolicyService(user=self.stranger).approve_application(app),
                       lambda: PolicyService(user=self.stranger).reject_application(app, "no")):
            with self.assertRaises(PermissionError):
                action()
        app.refresh_from_db()
        self.assertEqual(app.status, "submitted")
        self.assertFalse(Policy.objects.exists())

    def test_nobody_decides_their_own_application_even_with_a_reviewer_role(self):
        reviewer_app = self.submitted(self.agent)
        with self.assertRaises(PermissionError):
            PolicyService(user=self.agent).approve_application(reviewer_app)
        with self.assertRaises(PermissionError):
            PolicyService(user=self.agent).reject_application(reviewer_app, "no")

    def test_an_application_assigned_to_one_agent_is_off_limits_to_another(self):
        app = self.submitted()
        PolicyApplication.objects.filter(pk=app.pk).update(assigned_agent=self.agent)
        with self.assertRaises(PermissionError):
            PolicyService(user=self.other_agent).approve_application(app)
        with self.assertRaises(PermissionError):
            PolicyService(user=self.other_agent).reject_application(app, "no")
        self.assertEqual(PolicyService(user=self.agent).approve_application(app).status, "pending")

    def test_a_draft_cannot_be_decided(self):
        draft = self.application()
        with self.assertRaises(ValueError):
            PolicyService(user=self.agent).approve_application(draft)
        with self.assertRaises(ValueError):
            PolicyService(user=self.agent).reject_application(draft, "no")

    def test_rejection_needs_a_real_reason_and_records_who_and_why(self):
        app = self.submitted()
        for blank in ("", "   "):
            with self.subTest(reason=blank), self.assertRaises(ValueError):
                PolicyService(user=self.agent).reject_application(app, blank)
        rejected = PolicyService(user=self.agent).reject_application(app, "Outside appetite")
        self.assertEqual((rejected.status, rejected.rejection_reason, rejected.reviewed_by), ("rejected", "Outside appetite", self.agent))
        with self.assertRaises(ValueError):
            PolicyService(user=self.agent).approve_application(rejected)
        with self.assertRaises(ValueError):
            PolicyService(user=self.agent).reject_application(rejected, "again")
        self.assertFalse(Policy.objects.exists())

    def test_approval_creates_a_pending_policy_from_the_application(self):
        app = self.submitted()
        policy = PolicyService(user=self.agent).approve_application(app, notes="ok")
        app.refresh_from_db()
        self.assertEqual((policy.status, policy.customer, policy.coverage_amount), ("pending", self.customer, Decimal("10000")))
        self.assertEqual(policy.end_date, policy.start_date.replace(year=policy.start_date.year + 1) if not (policy.start_date.month == 2 and policy.start_date.day == 29) else policy.end_date)
        self.assertEqual((app.status, app.policy, app.reviewed_by), ("approved", policy, self.agent))

    def test_premium_follows_payment_frequency(self):
        service = PolicyService(user=self.agent)
        expected = {"annual": "2000.00", "semi_annual": "2020.00", "quarterly": "2060.00", "monthly": "2100.00"}
        for frequency, amount in expected.items():
            with self.subTest(frequency=frequency):
                self.assertEqual(service.calculate_premium(self.application(payment_frequency=frequency)), Decimal(amount))


class PolicyCancellationTests(Base):
    def test_only_live_policies_can_be_cancelled(self):
        service = PolicyService(user=self.agent)
        policy = self.active_policy()
        cancelled = service.cancel_policy(policy, "customer request")
        self.assertEqual(cancelled.status, "cancelled")
        for status in ("cancelled", "expired", "lapsed"):
            Policy.objects.filter(pk=policy.pk).update(status=status)
            policy.refresh_from_db()
            with self.subTest(status=status), self.assertRaises(ValueError):
                service.cancel_policy(policy)

    def test_expiring_policies_window(self):
        policy = self.active_policy()
        today = timezone.localdate()
        service = PolicyService(user=self.agent)
        Policy.objects.filter(pk=policy.pk).update(end_date=today + timedelta(days=10))
        self.assertEqual(list(service.get_expiring_policies(30)), [policy])
        Policy.objects.filter(pk=policy.pk).update(end_date=today + timedelta(days=60))
        self.assertEqual(list(service.get_expiring_policies(30)), [])
        Policy.objects.filter(pk=policy.pk).update(end_date=today - timedelta(days=1))
        self.assertEqual(list(service.get_expiring_policies(30)), [])


class ClaimRuleTests(Base):
    def test_claims_need_an_active_policy_of_your_own_and_a_sane_amount(self):
        policy = self.active_policy()
        service = ClaimService(user=self.customer)
        today = timezone.localdate()
        cases = [
            ("zero", today, Decimal("0")),
            ("negative", today, Decimal("-5")),
            ("over coverage", today, Decimal("10001")),
            ("future incident", today + timedelta(days=1), Decimal("100")),
            ("before the policy", policy.start_date - timedelta(days=1), Decimal("100")),
            ("not a number", today, Decimal("NaN")),
        ]
        for name, when, amount in cases:
            with self.subTest(name), self.assertRaises(ValueError):
                service.create_claim(self.customer, policy, when, "Loss", amount)
        with self.assertRaises(PermissionDenied):  # filing as somebody else
            ClaimService(user=self.stranger).create_claim(self.customer, policy, today, "Loss", Decimal("100"))
        with self.assertRaises(ValueError):  # someone else's policy
            ClaimService(user=self.stranger).create_claim(self.stranger, policy, today, "Loss", Decimal("100"))
        self.assertFalse(Claim.objects.exists())

    def test_inactive_policies_take_no_claims(self):
        policy = self.active_policy()
        for status in ("pending", "cancelled", "expired"):
            Policy.objects.filter(pk=policy.pk).update(status=status)
            policy.refresh_from_db()
            with self.subTest(status=status), self.assertRaises(ValueError):
                ClaimService(user=self.customer).create_claim(self.customer, policy, timezone.localdate(), "Loss", Decimal("100"))

    def test_only_the_claimant_submits_and_only_once(self):
        policy = self.active_policy()
        service = ClaimService(user=self.customer)
        claim = service.create_claim(self.customer, policy, timezone.localdate(), "Loss", Decimal("100"))
        with self.assertRaises(PermissionDenied):
            ClaimService(user=self.agent).submit_claim(claim)
        claim = service.submit_claim(claim)
        with self.assertRaises(ValueError):
            service.submit_claim(claim)
        self.assertEqual(claim.status_history.count(), 1)

    def test_customers_cannot_review_their_own_claim_or_anyone_elses(self):
        claim = self.submitted_claim()
        for who in (self.customer, self.stranger):
            with self.subTest(who=who.email):
                with self.assertRaises(PermissionDenied):
                    ClaimService(user=who).approve_claim(claim, Decimal("100"))
                with self.assertRaises(PermissionDenied):
                    ClaimService(user=who).reject_claim(claim, "no")

    def test_staff_cannot_hold_a_policy_so_they_cannot_be_their_own_claim_reviewer(self):
        from django.core.exceptions import ValidationError
        app = self.application(applicant=self.agent)
        app.status = "submitted"
        app.save(update_fields=["status"])
        with self.assertRaises(ValidationError):
            PolicyService(user=self.staff).approve_application(app)

    def test_a_claim_assigned_to_one_adjuster_is_off_limits_to_another(self):
        claim = self.submitted_claim()
        ClaimService(user=self.agent).assign_adjuster(claim, self.agent)
        with self.assertRaises(PermissionDenied):
            ClaimService(user=self.other_agent).approve_claim(claim, Decimal("100"))
        with self.assertRaises(PermissionDenied):
            ClaimService(user=self.other_agent).reject_claim(claim, "no")

    def test_approval_amounts_and_statuses(self):
        claim = self.submitted_claim("1000")
        service = ClaimService(user=self.agent)
        for bad in (Decimal("0"), Decimal("-1"), Decimal("1000.01"), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(amount=str(bad)), self.assertRaises(ValueError):
                service.approve_claim(claim, bad)
        partial = service.approve_claim(claim, Decimal("400"))
        self.assertEqual((partial.status, partial.approved_amount), ("partially_approved", Decimal("400")))
        with self.assertRaises(ValueError):  # already decided
            service.approve_claim(partial, Decimal("400"))
        with self.assertRaises(ValueError):
            service.reject_claim(partial, "changed my mind")

    def test_full_approval_is_approved(self):
        claim = self.submitted_claim("1000")
        self.assertEqual(ClaimService(user=self.agent).approve_claim(claim, Decimal("1000")).status, "approved")

    def test_whole_number_amounts_are_accepted(self):
        claim = self.submitted_claim("1000")
        self.assertEqual(ClaimService(user=self.agent).approve_claim(claim, 1000).status, "approved")

    def test_rejection_needs_a_real_reason_and_is_recorded(self):
        claim = self.submitted_claim()
        service = ClaimService(user=self.agent)
        for blank in ("", "   "):
            with self.subTest(reason=repr(blank)), self.assertRaises(ValueError):
                service.reject_claim(claim, blank)
        rejected = service.reject_claim(claim, "Not covered")
        self.assertEqual((rejected.status, rejected.rejection_reason, rejected.reviewed_by), ("rejected", "Not covered", self.agent))
        self.assertEqual([h.new_status for h in rejected.status_history.order_by("id")], ["submitted", "rejected"])

    def test_payout_stays_disabled_and_only_finished_claims_close(self):
        claim = self.submitted_claim()
        service = ClaimService(user=self.agent)
        with self.assertRaises(ValueError):
            service.mark_paid(claim, Decimal("100"))
        with self.assertRaises(ValueError):
            service.close_claim(claim)
        rejected = service.reject_claim(claim, "Not covered")
        closed = service.close_claim(rejected, "filed")
        self.assertEqual(closed.status, "closed")
        self.assertIn("Closed: filed", closed.adjuster_notes)

    def test_statistics_never_count_a_payout_that_cannot_happen(self):
        self.submitted_claim("1000")
        stats = ClaimService(user=self.agent).get_claim_statistics()
        self.assertEqual((stats["total"], stats["pending"], stats["paid"], stats["total_paid"]), (1, 1, 0, 0))


class BillingRuleTests(Base):
    def invoice(self, **kw):
        kw.setdefault("amount", Decimal("100.00"))
        kw.setdefault("due_date", timezone.localdate() + timedelta(days=5))
        return Invoice.objects.create(customer=self.customer, **kw)

    def test_invoices_get_unique_numbers_and_start_pending(self):
        a, b = self.invoice(), self.invoice()
        self.assertNotEqual(a.invoice_number, b.invoice_number)
        self.assertEqual((a.status, a.paid_amount, a.balance), ("pending", 0, Decimal("100.00")))

    def test_status_follows_payments_and_due_date(self):
        invoice = self.invoice()
        invoice.paid_amount = Decimal("40")
        invoice.update_status()
        self.assertEqual(invoice.status, "partial")
        invoice.paid_amount = Decimal("100")
        invoice.update_status()
        self.assertEqual(invoice.status, "paid")
        late = self.invoice(due_date=timezone.localdate() - timedelta(days=3))
        late.update_status()
        self.assertEqual((late.status, late.is_overdue, late.days_overdue), ("overdue", True, 3))

    def test_paid_and_cancelled_invoices_are_never_overdue(self):
        for status in ("paid", "cancelled"):
            invoice = self.invoice(due_date=timezone.localdate() - timedelta(days=30), status=status)
            self.assertFalse(invoice.is_overdue, status)

    def test_cancelling(self):
        service = BillingService(user=self.staff)
        cancelled = service.cancel_invoice(self.invoice(), "duplicate")
        self.assertEqual(cancelled.status, "cancelled")
        with self.assertRaises(ValueError):
            service.cancel_invoice(self.invoice(status="paid"))
        with self.assertRaises(ValueError):
            service.cancel_invoice(self.invoice(paid_amount=Decimal("10"), status="partial"))

    def test_money_cannot_move_through_the_legacy_paths(self):
        invoice = self.invoice()
        for who in (self.customer, self.staff):
            with self.subTest(who=who.email), self.assertRaises(ValueError):
                BillingService(user=who).record_payment(invoice, Decimal("100"), "cash")
        with self.assertRaises(ValueError):
            BillingService(user=self.staff).refund_payment(None)
        invoice.refresh_from_db()
        self.assertEqual((invoice.paid_amount, invoice.status), (0, "pending"))

    def test_policy_invoice_carries_the_premium_and_a_future_due_date(self):
        policy = self.active_policy()
        invoice = BillingService(user=self.staff).generate_policy_invoice(policy)
        self.assertEqual((invoice.customer, invoice.amount, invoice.policy), (self.customer, policy.premium_amount, policy))
        self.assertGreater(invoice.due_date, timezone.localdate())

    def test_overdue_listing_and_statistics(self):
        self.invoice()
        late = self.invoice(due_date=timezone.localdate() - timedelta(days=2))
        self.invoice(due_date=timezone.localdate() - timedelta(days=2), status="paid", paid_amount=Decimal("100"))
        service = BillingService(user=self.staff)
        self.assertEqual(list(service.get_overdue_invoices()), [late])
        stats = service.get_billing_statistics()
        self.assertEqual(stats["total_invoiced"], Decimal("300.00"))
        self.assertEqual(stats["total_collected"], Decimal("100.00"))
        self.assertEqual(stats["pending_amount"], Decimal("200.00"))


class AccessTests(Base):
    """Through the real URLs: people must not reach each other's records or staff pages."""

    def setUp(self):
        self.policy = self.active_policy()
        service = ClaimService(user=self.customer)
        self.claim = service.submit_claim(service.create_claim(self.customer, self.policy, timezone.localdate(), "Loss", Decimal("100")))
        self.invoice = Invoice.objects.create(customer=self.customer, amount=Decimal("50"), due_date=timezone.localdate())

    def get(self, who, name, *args):
        client = self.client_class()
        if who:
            client.force_login(who)
        return client.get(reverse(name, args=args))

    def test_anonymous_visitors_are_sent_to_sign_in(self):
        for name, args in (("claims:list", ()), ("claims:detail", (self.claim.pk,)), ("policies:list", ()),
                           ("policies:detail", (self.policy.pk,)), ("billing:invoices", ()),
                           ("billing:invoice_detail", (self.invoice.pk,))):
            with self.subTest(name=name):
                response = self.get(None, name, *args)
                self.assertEqual(response.status_code, 302)
                self.assertNotIn(self.claim.incident_description, response.content.decode(), "no record content before sign-in")

    def test_owners_see_their_own_records(self):
        for name, args in (("claims:detail", (self.claim.pk,)), ("policies:detail", (self.policy.pk,)),
                           ("billing:invoice_detail", (self.invoice.pk,))):
            with self.subTest(name=name):
                self.assertEqual(self.get(self.customer, name, *args).status_code, 200)

    def test_another_customer_gets_nothing_for_someone_elses_records(self):
        for name, args in (("claims:detail", (self.claim.pk,)), ("policies:detail", (self.policy.pk,)),
                           ("billing:invoice_detail", (self.invoice.pk,))):
            with self.subTest(name=name):
                self.assertIn(self.get(self.stranger, name, *args).status_code, (403, 404))

    def test_customers_cannot_open_staff_or_agent_pages(self):
        for name in ("claims:staff_list", "billing:staff_invoices", "billing:staff_invoice_create", "policies:agent_policies", "policies:agent_applications"):
            with self.subTest(name=name):
                self.assertNotEqual(self.get(self.customer, name).status_code, 200, name)

    def test_staff_can_open_staff_pages(self):
        for name in ("claims:staff_list", "billing:staff_invoices"):
            with self.subTest(name=name):
                self.assertEqual(self.get(self.staff, name).status_code, 200)

    def test_customers_cannot_decide_through_the_review_url(self):
        app = self.submitted(self.stranger)
        client = self.client_class()
        client.force_login(self.stranger)
        response = client.post(reverse("policies:application_review", args=[app.pk]), {"action": "approve"})
        self.assertNotEqual(response.status_code, 200)
        app.refresh_from_db()
        self.assertEqual(app.status, "submitted")
        self.assertFalse(Policy.objects.filter(customer=self.stranger).exists())
