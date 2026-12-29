"""
Opens maintenance tickets for faulty sensors.

"open_tickets" looks at every sensor of the operational STPs, as they are now:

- No data:        the sensor is silent
- Same value:     the sensor is stuck
- Sudden changes: at least JUMPS_NEEDED of them in the last 24 hours

If all sensors of a site are silent, the cause is most likely shared (power,
network), so the site gets one ticket instead of one for each sensor.

After a ticket is resolved, only what happens AFTER that moment counts. So a
repaired sensor does not get a new ticket for its old readings, but a sensor
that is still faulty does.
"""

from collections import defaultdict
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from analytics.availability import OFFLINE_AFTER_INTERVALS
from stations.models import STP, Site
from trust.checks import check_sensors

from .models import Ticket

# Long enough to see that a sensor with one reading a week has gone silent.
DAYS_TO_CHECK = 31
JUMPS_NEEDED = 3

Problem = Ticket.Problem


def show_time(moment):
    return f"{timezone.localtime(moment):%d %b %Y, %H:%M}"


def find_problem(sensor, repaired_at, now):
    """Return (problem, description) for a sensor that is faulty now, or None."""
    if sensor.is_silent:
        moments = [moment for moment in (sensor.last_reading, repaired_at) if moment]
        allowed = sensor.interval * OFFLINE_AFTER_INTERVALS
        if not moments or now - max(moments) > allowed:
            since = (
                f"since {show_time(sensor.last_reading)}"
                if sensor.last_reading
                else f"for at least {DAYS_TO_CHECK} days"
            )
            return Problem.SILENT, f"No value has arrived {since}."
        return None

    if sensor.is_stuck_now:
        run = sensor.stuck[-1]
        start = max(run.start, repaired_at) if repaired_at else run.start
        if run.end - start >= timedelta(hours=sensor.rule.stuck_hours):
            return (
                Problem.STUCK,
                f"The value has been exactly {run.value} since {show_time(run.start)}.",
            )

    since = now - timedelta(days=1)
    if repaired_at:
        since = max(since, repaired_at)
    jumps = [jump for jump in sensor.jumps if jump.at >= since]
    if len(jumps) >= JUMPS_NEEDED:
        return (
            Problem.JUMPS,
            f"{len(jumps)} sudden changes in the last 24 hours. The newest value was "
            f"{jumps[-1].value} at {show_time(jumps[-1].at)}.",
        )
    return None


def last_repairs():
    """Return {(site id, parameter id): when its newest ticket was resolved}."""
    resolved = Ticket.objects.filter(status=Ticket.Status.RESOLVED).order_by()
    rows = resolved.values_list("site_id", "parameter_id").annotate(Max("resolved_at"))
    return {(site_id, parameter_id): at for site_id, parameter_id, at in rows}


def open_tickets(now=None):
    """Open a ticket for every new fault, and return the new tickets."""
    now = now or timezone.now()
    # A plant that is closed or under maintenance is expected to act strangely.
    sites = Site.objects.filter(stp__status=STP.Status.OPERATIONAL)
    by_site = defaultdict(list)
    for sensor in check_sensors(sites, now - timedelta(days=DAYS_TO_CHECK), now, now):
        by_site[sensor.site].append(sensor)

    repairs = last_repairs()
    unresolved = set(
        Ticket.objects.unresolved().values_list("site_id", "parameter_id", "problem")
    )
    covered = {(site_id, parameter_id) for site_id, parameter_id, _ in unresolved}
    created = []
    for site, sensors in by_site.items():
        site_repair = repairs.get((site.pk, None))
        found = []
        for sensor in sensors:
            repair = repairs.get((site.pk, sensor.parameter.pk))
            moments = [moment for moment in (repair, site_repair) if moment]
            fault = find_problem(sensor, max(moments, default=None), now)
            if fault:
                found.append((sensor.parameter, *fault))

        site_is_known = (site.pk, None, Problem.SILENT) in unresolved
        all_silent = len(sensors) > 1 and all(sensor.is_silent for sensor in sensors)
        if all_silent:
            if found and not site_is_known:
                text = (
                    "No sensor of this site sends data. "
                    f"The last reading came on {show_time(site.last_data_received)}."
                )
                created.append(create_ticket(site, None, Problem.SILENT, text))
            continue
        for parameter, problem, text in found:
            if (site.pk, parameter.pk) in covered:
                continue
            # The site's own ticket already covers sensors that are still silent.
            if site_is_known and problem == Problem.SILENT:
                continue
            created.append(create_ticket(site, parameter, problem, text))
    return [ticket for ticket in created if ticket]


def create_ticket(site, parameter, problem, description):
    try:
        with transaction.atomic():
            ticket = Ticket.objects.create(
                site=site, parameter=parameter, problem=problem, description=description
            )
            ticket.events.create(action="Opened", is_automatic=True)
    except IntegrityError:
        return None  # Another check opened the same ticket a moment ago.
    return ticket
