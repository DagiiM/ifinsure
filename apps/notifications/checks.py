from django.core.checks import Error, register

from .notify.config import problems


@register()
def notify_settings(app_configs, **kwargs):
    return [Error(text, id="notifications.E001") for text in problems()]
