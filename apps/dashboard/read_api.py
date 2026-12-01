"""Compact, fresh, owner-scoped read interface for authenticated customers.

No shared response cache, financial authority changes or authentication bypass.
Use existing session authentication; unsafe methods are not supported.
"""
from decimal import Decimal
from django.db.models import Q, Count, Sum, F
from django.http import JsonResponse
from .read_model import customer_summary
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
        summary = customer_summary(user.pk)
        if summary is None:
            return JsonResponse({"error": "forbidden"}, status=403)
        for field in ("total_due", "total_coverage"):
            summary[field] = format(summary[field], ".2f")
        return JsonResponse({"resource": "summary", **summary})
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
