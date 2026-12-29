"""
Opens maintenance tickets for faulty sensors.

    python manage.py check_sensors          one check, then stop
    python manage.py check_sensors --loop   a check every 15 minutes
"""

import time

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from django.utils import timezone

from tickets.services import open_tickets

MINUTES = 15


class Command(BaseCommand):
    help = "Open maintenance tickets for faulty sensors."

    def add_arguments(self, parser):
        parser.add_argument(
            "--loop", action="store_true", help=f"Repeat every {MINUTES} minutes."
        )

    def handle(self, *args, **options):
        if not options["loop"]:
            self.run_check()
            return
        while True:
            try:
                self.run_check()
            except OperationalError as error:
                self.stderr.write(f"Database not reachable, trying again later: {error}")
            time.sleep(MINUTES * 60)
            # The database may have restarted in the meantime.
            close_old_connections()

    def run_check(self):
        tickets = open_tickets()
        self.stdout.write(
            f"{timezone.localtime():%d %b %Y, %H:%M} IST: opened {len(tickets)} tickets."
        )
        self.stdout.flush()
