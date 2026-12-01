"""Dedicated signed ifinpay event receiver."""
import logging
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from apps.payments.services.ifinpay_service import enabled, consume_event

logger = logging.getLogger(__name__)

@csrf_exempt
@require_POST
def ifinpay_webhook(request):
    if not enabled():
        return HttpResponse(status=503)
    if len(request.body) > 256 * 1024:
        return HttpResponse(status=413)
    try:
        consume_event(request.body, request.headers.get("Pay-Signature", ""))
    except Exception as exc:
        # Never log the raw event, client secret, credential or exception message.
        logger.warning("ifinpay event rejected or needs reconciliation: %s", type(exc).__name__)
        return JsonResponse({"status": "not_processed"}, status=503)
    return HttpResponse(status=204)
