"""
Context processors for global resource apps.

Provides notification count and search availability globally.
"""

from django.conf import settings
from django.core.cache import cache


def _badge_value(key, loader):
    """Cache only non-authoritative user-scoped counters; fall back to DB."""
    ttl = getattr(settings, "UI_BADGE_CACHE_SECONDS", 0)
    if ttl <= 0:
        return loader()
    try:
        value = cache.get(key)
        if value is not None:
            return value
    except Exception:
        return loader()
    value = loader()
    try:
        cache.set(key, value, timeout=ttl)
    except Exception:
        pass
    return value


def notifications_context(request):
    """
    Add notification data to template context.
    
    Returns:
        - unread_notifications_count: Number of unread notifications
        - has_notifications: Whether user has any unread notifications
    """
    context = {
        'unread_notifications_count': 0,
        'has_notifications': False,
    }
    
    if request.user.is_authenticated:
        try:
            from apps.notifications.services import NotificationService
            service = NotificationService(request.user)
            count = _badge_value(f'ui-badge:v1:notifications:{request.user.pk}', lambda: service.get_unread_count(request.user))
            context['unread_notifications_count'] = count
            context['has_notifications'] = count > 0
        except Exception:
            pass
    
    return context


def search_context(request):
    """
    Add search data to template context.
    
    Returns:
        - search_enabled: Whether search is available
        - search_models: List of searchable model names
    """
    context = {
        'search_enabled': True,
        'search_models': [],
    }
    
    if request.user.is_authenticated:
        try:
            from apps.search.services import SearchService
            context['search_models'] = SearchService.get_registered_models()
        except Exception:
            pass
    
    return context


def trash_context(request):
    """
    Add trash data to template context.
    
    Returns:
        - trash_count: Number of items in trash
        - trash_expiring_soon: Number of items expiring soon
    """
    context = {
        'trash_count': 0,
        'trash_expiring_soon': 0,
    }
    
    if request.user.is_authenticated:
        # The shared header only needs two counts, not the full trash report.
        from django.db.models import Count, Q
        from django.utils import timezone
        from apps.trash.services import TrashService
        now = timezone.now()
        def load_counts():
            return TrashService(request.user).get_all_trashed().aggregate(
                trash_count=Count('pk'),
                trash_expiring_soon=Count('pk', filter=Q(expires_at__gt=now, expires_at__lte=now + timezone.timedelta(days=7))),
            )
        scope = "admin" if request.user.is_superuser else "self"
        counts = _badge_value(f"ui-badge:v1:trash:{request.user.pk}:{scope}", load_counts)
        context.update(counts)
    
    return context
