"""Template helpers for the ui-skill kit.

``{{ obj.status|status_class }}`` -> "c-status c-status--ok". Colour is never the only
signal: templates always print the status word next to it.
"""
from django import template

register = template.Library()

OK = {
    "active", "approved", "paid", "completed", "verified", "resolved", "success",
    "delivered", "sent", "published", "won", "qualified", "partially_approved",
    "confirmed", "converted", "enabled", "connected", "credit", "deposit",
}
BAD = {
    "rejected", "failed", "cancelled", "canceled", "expired", "overdue", "lapsed",
    "error", "declined", "lost", "churned", "suspended", "restricted", "reversed",
    "urgent", "escalated", "disabled", "disconnected",
}
WARN = {
    "pending", "draft", "partial", "processing", "verifying", "awaiting_proof",
    "pending_customer", "pending_approval", "requires_more", "proof_submitted",
    "warning", "open", "reopened", "high",
}
INFO = {
    "submitted", "under_review", "in_progress", "assigned", "investigating",
    "new", "contacted", "proposal", "negotiation", "lead", "prospect", "created",
}


@register.filter
def status_tone(value):
    key = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if key in OK:
        return "ok"
    if key in BAD:
        return "bad"
    if key in WARN:
        return "warn"
    if key in INFO:
        return "info"
    return ""


@register.filter
def status_class(value):
    tone = status_tone(value)
    return f"c-status c-status--{tone}" if tone else "c-status"
