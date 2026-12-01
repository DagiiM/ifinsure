"""Compact, fresh, owner-scoped read interface for authenticated customers.

No shared response cache, financial authority changes or authentication bypass.
Use existing session authentication; unsafe methods are not supported.
"""
from decimal import Decimal
from django.db.models import Q, Count, Sum, F
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from apps.policies.models import Policy
from apps.claims.models import Claim
from apps.billing.models import Invoice

@never_cache
@require_safe
def customer_read(request, resource):
    user = request.user
    if not user.is_authenticated:
        return JsonResponse({"error": "authentication_required"}, status=401)
    if not user.is_active or not user.is_customer:
        return JsonResponse({"error": "forbidden"}, status=403)
    policies = Policy.objects.filter(customer_id=user.pk, is_active=True)
    claims = Claim.objects.filter(claimant_id=user.pk, is_active=True)
    invoices = Invoice.objects.filter(customer_id=user.pk, is_active=True)
    if resource == "summary":
        today = timezone.localdate()
        active = policies.filter(status="active").aggregate(
            policy_count=Count("pk"),
            total_coverage=Sum("coverage_amount"),
            expiring_soon=Count("pk", filter=Q(end_date__range=(today, today+timezone.timedelta(days=30)))))
        bill = invoices.aggregate(
            total_due=Sum(F("amount") - F("paid_amount"), filter=Q(status__in=("pending","partial","overdue"))),
            overdue_count=Count("pk", filter=Q(status="overdue")))
        active["total_coverage"] = format(active["total_coverage"] or Decimal("0"), ".2f")
        bill["total_due"] = format(bill["total_due"] or Decimal("0"), ".2f")
        pending_claims = claims.filter(status__in=("submitted","under_review","investigating")).count()
        return JsonResponse({"resource": "summary", **active, **bill, "pending_claims": pending_claims})
    try:
        cursor = int(request.GET.get("before", str(2**63-1)))
        if not 1 <= cursor <= 2**63-1:
            raise ValueError
    except (TypeError, ValueError):
        return JsonResponse({"error": "invalid_cursor"}, status=400)
    if resource == "policies":
        qs = policies.values("id", "policy_number", "status", "start_date", "end_date",
                            "premium_amount", "coverage_amount", product_name=F("product__name"))
    elif resource == "invoices":
        qs = invoices.values("id", "invoice_number", "status", "issued_date", "due_date",
                            "amount", "paid_amount", balance=F("amount")-F("paid_amount"))
    elif resource == "claims":
        qs = claims.values("id", "claim_number", "status", "incident_date", "claimed_amount")
    else:
        return JsonResponse({"error": "unknown_resource"}, status=404)
    rows = list(qs.filter(pk__lt=cursor).order_by("-pk")[:21])
    for row in rows:
        for key, value in row.items():
            if isinstance(value, Decimal):
                row[key] = format(value, ".2f")
    return JsonResponse({"resource": resource, "items": rows[:20],
                         "next_before": rows[19]["id"] if len(rows)>20 else None})
