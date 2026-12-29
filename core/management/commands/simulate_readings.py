"""
Adds made-up new readings to the demo plants, like a live monitoring system.

    python manage.py simulate_readings          one round, then stop
    python manage.py simulate_readings --loop   a new round every 15 minutes

Only plants made by "load_demo_data" get readings. Your own plants are never touched.
"""

import random
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from django.utils import timezone

from core import demo
from readings.models import Reading
from stations.models import Site

MINUTES = 15


def current_slot():
    """The latest quarter hour: 10:00, 10:15, 10:30 or 10:45."""
    now = timezone.now()
    return now.replace(minute=now.minute // MINUTES * MINUTES, second=0, microsecond=0)


class Command(BaseCommand):
    help = "Add made-up new readings to the demo plants."

    def add_arguments(self, parser):
        parser.add_argument(
            "--loop", action="store_true", help=f"Repeat every {MINUTES} minutes."
        )

    def handle(self, *args, **options):
        self.run_round()
        while options["loop"]:
            # Wait for the next quarter hour, plus a moment to be safely past it.
            wait = current_slot() + timedelta(minutes=MINUTES, seconds=2) - timezone.now()
            time.sleep(max(wait.total_seconds(), 1))
            self.run_round()

    def run_round(self):
        # The database may have restarted while this command was sleeping.
        close_old_connections()
        slot = current_slot()
        try:
            count = self.add_readings(slot)
        except OperationalError as error:
            self.stderr.write(f"Database not reachable, trying again later: {error}")
            return
        local_time = timezone.localtime(slot)
        self.stdout.write(f"{local_time:%d %b %Y, %H:%M} IST: added {count} readings.")
        self.stdout.flush()

    def add_readings(self, slot):
        sites = (
            Site.objects.filter(stp__code__in=demo.SHARE_LEFT, is_active=True)
            .exclude(code=demo.SILENT_SITE_CODE)
            .select_related("stp")
        )
        count = 0
        for site in sites:
            # Restarting the command must not add a second reading to a slot.
            if site.readings.filter(reading_at__gte=slot).exists():
                continue
            last = site.readings.exclude(totalizer=None).order_by("-reading_at").first()
            totalizer = last.totalizer if last else demo.FIRST_TOTALIZER
            values = demo.make_values(random, site, MINUTES, totalizer)
            demo.add_faults(random, site, values)
            # save() also checks the limits and updates "last data received".
            Reading(site=site, reading_at=slot, **values).save()
            count += 1
        return count
