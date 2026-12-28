"""
Data availability: are the sites sending readings as often as expected?

HOW IT IS CALCULATED

1. Every site has its own "expected reading interval", for example every hour.
   Sites without one are listed, but get no percentage.
2. The period is divided into slots of that length, counted from midnight
   (Indian time) at the start of the period.
3. Expected = the number of finished slots. Received = the number of those
   slots with at least one reading. Ten readings in one hour count once, so
   they cannot hide nine empty hours.
4. Counting starts when the site starts: on its installation date or, if that
   is empty, when it was added here or its first reading, whichever is earlier.
5. The slot that is still running is not counted yet.

A site is offline when its newest reading is older than two intervals. Allowing
two avoids false alarms when a reading is slightly late.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.db.models import Min
from django.utils import timezone

from readings.models import Reading
from stations.models import Site

OFFLINE_AFTER_INTERVALS = 2


def percentage(received, expected):
    return received / expected * 100 if expected else None


def site_status(site, now=None):
    """Return "online", "offline" or "unscheduled" for a site right now."""
    if not site.expected_interval:
        return "unscheduled"
    now = now or timezone.now()
    allowed_age = timedelta(minutes=site.expected_interval) * OFFLINE_AFTER_INTERVALS
    if site.last_data_received and now - site.last_data_received <= allowed_age:
        return "online"
    return "offline"


@dataclass
class SiteAvailability:
    site: Site
    status: str
    expected: int | None  # None when the site has no schedule
    received: int | None

    @property
    def missing(self):
        return None if self.expected is None else self.expected - self.received

    @property
    def percent(self):
        return percentage(self.received, self.expected)


def site_start(site):
    """When the site should have started sending readings."""
    if site.installation_date:
        return timezone.make_aware(datetime.combine(site.installation_date, time.min))
    if site.first_reading:
        return min(site.first_reading, site.created_at)
    return site.created_at


def availability_by_site(sites, start, end, now=None):
    """
    Return a SiteAvailability for each active site, from "start" up to, but
    not including, "end".
    """
    now = now or timezone.now()
    end = min(end, now)
    sites = list(
        sites.filter(is_active=True)
        .select_related("stp__state")
        .annotate(first_reading=Min("readings__reading_at"))
    )

    # {site id: {slot numbers that have a reading}}
    filled = defaultdict(set)
    intervals = {
        site.pk: timedelta(minutes=site.expected_interval)
        for site in sites
        if site.expected_interval
    }
    times = Reading.objects.filter(
        site_id__in=intervals, reading_at__gte=start, reading_at__lt=end
    )
    for site_id, reading_at in times.order_by().values_list("site_id", "reading_at"):
        filled[site_id].add((reading_at - start) // intervals[site_id])

    results = []
    for site in sites:
        expected = received = None
        if site.pk in intervals:
            interval = intervals[site.pk]
            first_slot = max((site_start(site) - start) // interval, 0)
            slot_count = max((end - start) // interval, 0)  # Finished slots only
            expected = max(slot_count - first_slot, 0)
            received = sum(first_slot <= slot < slot_count for slot in filled[site.pk])
        results.append(
            SiteAvailability(site, site_status(site, now), expected, received)
        )
    return results


def availability_by_stp(site_results):
    """Add up the sites of each STP."""
    totals = {}
    for result in site_results:
        row = totals.setdefault(
            result.site.stp_id,
            {"stp": result.site.stp, "sites": 0, "offline": 0, "expected": 0, "received": 0},
        )
        row["sites"] += 1
        row["offline"] += result.status == "offline"
        row["expected"] += result.expected or 0
        row["received"] += result.received or 0
    for row in totals.values():
        row["missing"] = row["expected"] - row["received"]
        row["percent"] = percentage(row["received"], row["expected"])
    return list(totals.values())
