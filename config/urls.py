"""
URL configuration for ifinsure project.
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from apps.core.views.storage import protected_media, document_library
from apps.payments.webhooks import ifinpay_webhook
from django.http import JsonResponse
from django.db import connection
from django.core.cache import cache
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache
import secrets


@never_cache
@require_safe
def health_check(request):
    """Readiness check: database and cache, without exposing configuration."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            if cursor.fetchone()[0] != 1:
                raise RuntimeError("Database unavailable")
        key = "health:" + secrets.token_hex(12)
        cache.set(key, "ok", timeout=10)
        if cache.get(key) != "ok":
            raise RuntimeError("Cache unavailable")
        cache.delete(key)
    except Exception:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "healthy", "service": "ifinsure"})

# Admin site customization
admin.site.site_header = 'ifinsure Administration'
admin.site.site_title = 'ifinsure Admin'
admin.site.index_title = 'Administration Dashboard'

urlpatterns = [
    path('payments/ifinpay/webhook/', ifinpay_webhook, name='ifinpay_webhook'),
    path('media/<path:name>', protected_media, name='protected_media'),
    path('documents/', document_library, name='document_library'),
    path('health/', health_check, name='health_check'),
    path('admin/', admin.site.urls),
    path('', include('apps.dashboard.urls')),
    path('', include('apps.core.urls')),  # Reviews, sitemap
    path('accounts/', include('apps.accounts.urls')),
    path('crm/', include('apps.crm.urls')),
    path('policies/', include('apps.policies.urls')),
    path('claims/', include('apps.claims.urls')),
    path('billing/', include('apps.billing.urls')),
    path('wallet/', include('apps.wallets.urls')),
    path('workflow/', include('apps.workflow.urls')),
    path('integrations/', include('apps.integrations.urls')),
    # Global resource apps
    path('notifications/', include('apps.notifications.urls')),
    path('search/', include('apps.search.urls')),
    path('trash/', include('apps.trash.urls')),
]

# Serve media files in development
if settings.DEBUG:
    
    # Debug toolbar
    try:
        import debug_toolbar
        urlpatterns = [
            path('__debug__/', include(debug_toolbar.urls)),
        ] + urlpatterns
    except ImportError:
        pass

# Custom error handlers
handler404 = 'apps.core.views.handler404'
handler500 = 'apps.core.views.handler500'
