"""Send due Notify outbox rows and look up what Notify has accepted.

Run it from a scheduler (cron, systemd timer) every minute, or with --loop.
It never resends under a new key and never treats sent/unknown as failure.
"""
import time

from django.core.management.base import BaseCommand, CommandError

from apps.notifications.models import NotifyOutbox
from apps.notifications.notify.config import problems
from apps.notifications.services import NotifyOutboxService


class Command(BaseCommand):
    help = "Dispatch due Notify outbox rows (send, then poll accepted messages)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50, help="rows per pass (default 50)")
        parser.add_argument("--loop", action="store_true", help="keep running")
        parser.add_argument("--interval", type=int, default=15, help="seconds between passes with --loop")

    def handle(self, *args, **options):
        if not NotifyOutboxService.enabled():
            raise CommandError("Notify is not enabled (set NOTIFY_ENABLED=true).")
        found = problems()
        if found:
            raise CommandError("Notify is misconfigured: " + "; ".join(found))
        service = NotifyOutboxService()
        while True:
            counts = service.run_due(limit=options["limit"])
            waiting = NotifyOutbox.objects.filter(status=NotifyOutbox.STATUS_PENDING).count()
            parked = NotifyOutbox.objects.filter(status=NotifyOutbox.STATUS_PARKED).count()
            self.stdout.write(
                "sent={sent} accepted={accepted} retry={retry} rejected={rejected} "
                "parked={parked_now} polled={polled} | pending={waiting} needs_attention={parked}".format(
                    parked_now=counts["parked"], waiting=waiting, parked=parked, **{
                        k: counts[k] for k in ("sent", "accepted", "retry", "rejected", "polled")
                    })
            )
            if not options["loop"]:
                return
            time.sleep(options["interval"])
