import time
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from apps.notifications.services.outbox_service import process_one

class Command(BaseCommand):
    help = "Drain committed email jobs without holding DB locks during SMTP."
    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
    def handle(self, *args, **options):
        while True:
            close_old_connections()
            worked = process_one()
            Path('/tmp/ifinsure-notification-heartbeat').touch()
            if options["once"]:
                return
            if not worked:
                time.sleep(2)
