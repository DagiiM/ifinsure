"""Read-only deployment gates. No live payment or insurer side effects."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from cryptography.fernet import Fernet
from apps.payments.services.ifinpay_service import enabled

class Command(BaseCommand):
    help = "Check production release prerequisites without exposing secrets."
    def add_arguments(self, parser):
        parser.add_argument("--allow-http-test", action="store_true", help="Disposable local smoke environment only.")
        parser.add_argument("--before-migrate", action="store_true", help="Skip only the pending migration check.")

    def handle(self, *args, **options):
        failures = []
        secret = getattr(settings, "SECRET_KEY", "") or ""
        if settings.DEBUG or len(secret) < 50 or secret.startswith(("django-insecure-", "CHANGE_ME")):
            failures.append("Production DEBUG/SECRET_KEY configuration is unsafe.")
        if not settings.ALLOWED_HOSTS or "*" in settings.ALLOWED_HOSTS:
            failures.append("Explicit allowed hosts are required.")
        if connection.vendor != "postgresql":
            failures.append("PostgreSQL is required.")
        if not options["allow_http_test"] and not (settings.SECURE_SSL_REDIRECT and settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE):
            failures.append("HTTPS and secure session/CSRF cookies are required.")
        if enabled():
            failures.append("Sandbox payment mode must be disabled for production release.")
        keys = getattr(settings, "INTEGRATION_ENCRYPTION_KEYS", [])
        try:
            if not keys:
                raise ValueError
            for key in keys:
                Fernet(key.encode("ascii"))
        except (ValueError, TypeError, UnicodeError):
            failures.append("Valid separately managed integration encryption keys are required.")
        if not options["before_migrate"]:
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                failures.append("Database migrations are pending.")
        if failures:
            raise CommandError("\n".join(failures))
        self.stdout.write(self.style.SUCCESS("Release configuration preflight passed; this does not certify external payment or insurer systems."))
