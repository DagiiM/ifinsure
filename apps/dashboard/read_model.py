"""Fresh customer summary in one SQL statement, without stale materialized balances."""
from django.contrib.auth import get_user_model
from django.db.models import Count, Sum, F, Q, OuterRef, Subquery, IntegerField, DecimalField, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from decimal import Decimal
from apps.policies.models import Policy
from apps.claims.models import Claim
from apps.billing.models import Invoice

def customer_summary_queryset(user_id):
    today = timezone.localdate()
    policies = Policy.objects.filter(customer_id=OuterRef("pk"), is_active=True, status="active").order_by().values("customer_id")
    claims = Claim.objects.filter(claimant_id=OuterRef("pk"), is_active=True,
        status__in=("submitted", "under_review", "investigating")).order_by().values("claimant_id")
    invoices = Invoice.objects.filter(customer_id=OuterRef("pk"), is_active=True).order_by().values("customer_id")
    def count(qs, condition=None):
        expr = Count("pk", filter=condition) if condition is not None else Count("pk")
        return Coalesce(Subquery(qs.annotate(result=expr).values("result")[:1], output_field=IntegerField()), Value(0))
    def money(qs, expr):
        field = DecimalField(max_digits=24, decimal_places=2)
        return Coalesce(Subquery(qs.annotate(result=expr).values("result")[:1], output_field=field),
                        Value(Decimal("0"), output_field=field), output_field=field)
    fields = {
        "policy_count": count(policies),
        "expiring_soon": count(policies, Q(end_date__range=(today, today + timezone.timedelta(days=30)))),
        "total_coverage": money(policies, Sum("coverage_amount")),
        "pending_claims": count(claims),
        "total_due": money(invoices, Sum(F("amount")-F("paid_amount"), filter=Q(status__in=("pending","partial","overdue")))),
        "overdue_count": count(invoices, Q(status="overdue")),
    }
    return get_user_model().objects.filter(pk=user_id, is_active=True).annotate(**fields).values(*fields)

def customer_summary(user_id):
    return customer_summary_queryset(user_id).first()
