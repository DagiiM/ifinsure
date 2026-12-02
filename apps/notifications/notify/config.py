"""Build a NotifyClient from Django settings, failing closed on anything unclear."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .client import NotifyClient
from .contract import ValidationError, validate_endpoint


def problems() -> list:
    """Why Notify cannot be used with the current settings (empty when fine or disabled)."""
    if not getattr(settings, "NOTIFY_ENABLED", False):
        return []
    found = []
    try:
        validate_endpoint(settings.NOTIFY_BASE_URL)
    except ValidationError as exc:
        found.append(f"NOTIFY_BASE_URL: {exc}")
    key = settings.NOTIFY_API_KEY
    if not key or len(key) > 512 or not all(0x21 <= ord(c) <= 0x7E for c in key):
        found.append("NOTIFY_API_KEY is missing or malformed")
    if settings.NOTIFY_EXPECT_SANDBOX not in ("true", "false"):
        found.append(
            "NOTIFY_EXPECT_SANDBOX must be 'true' (staging) or 'false' (production); "
            "it is never assumed, so a sandbox workspace cannot pass as live"
        )
    if settings.NOTIFY_EXPECT_SANDBOX == "false" and not settings.DEBUG and settings.NOTIFY_BASE_URL.startswith("http://"):
        found.append("production Notify traffic must use HTTPS")
    return found


def client_from_settings() -> NotifyClient:
    found = problems()
    if not getattr(settings, "NOTIFY_ENABLED", False):
        raise ImproperlyConfigured("Notify is not enabled (NOTIFY_ENABLED)")
    if found:
        raise ImproperlyConfigured("Notify is misconfigured: " + "; ".join(found))
    return NotifyClient(
        settings.NOTIFY_BASE_URL,
        settings.NOTIFY_API_KEY,
        timeout=settings.NOTIFY_TIMEOUT_SECONDS,
        expect_sandbox=settings.NOTIFY_EXPECT_SANDBOX == "true",
    )
