"""
Sensor health: can the readings be trusted?

A "sensor" here is one parameter at one site, for example pH at the Kanpur outlet.

THE CHECKS (the limits are in SensorRule and can be changed on the website)

1. Same value: the value did not change for a number of hours, over at least
   MIN_STUCK_READINGS readings. Real water always varies a little.
2. Sudden change: the value is far from the middle value (median) of the
   readings just before it. The median is used because one wrong reading
   cannot shift it, so the normal readings after a spike are not flagged too.
3. Missing: an expected reading did not arrive. The period is divided into
   slots, exactly as in analytics/availability.py.

THE SCORE

    score = slots with a normal-looking reading / expected slots x 100

So 90 means: of all the readings this sensor should have sent, 90% arrived and
looked normal. Without a reporting interval nothing is "expected", and the score
is the share of the received readings that looked normal.

"Suspicious" does not mean "wrong". It means that a person should have a look.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from django.db.models import Count, F, Min
from django.utils import timezone

from analytics.availability import OFFLINE_AFTER_INTERVALS, percentage, site_start
from readings.models import Reading
from stations.models import Site

from .models import SensorRule

MIN_STUCK_READINGS = 4
JUMP_COMPARES_WITH = 5  # Readings before the one being checked
JUMP_NEEDS = 3  # With fewer earlier readings, "normal" is not known yet

HEALTHY_FROM = 90
WATCH_FROM = 70

# A parameter counts as a sensor of a site if it was measured in this many days
# before the site's newest reading. So a broken sensor is still listed, but a
# parameter that was typed in once, long ago, is not.
SENSOR_MEMORY = timedelta(days=30)


@dataclass
class StuckRun:
    """The same value again and again."""

    value: Decimal
    start: datetime
    end: datetime
    count: int

    @property
    def hours(self):
        return (self.end - self.start) / timedelta(hours=1)


@dataclass
class Jump:
    """One value far from the values just before it."""

    at: datetime
    value: Decimal
    usual: Decimal


def find_stuck(points, hours, zero_is_normal=False):
    """Return a StuckRun for each long repeat. "points" is [(time, value)], by time."""
    if not hours:
        return []
    runs = []
    first = 0
    for index in range(1, len(points) + 1):
        if index < len(points) and points[index][1] == points[first][1]:
            continue
        # The value changed, or the list ended: look at the run that just closed.
        run = StuckRun(
            points[first][1], points[first][0], points[index - 1][0], index - first
        )
        long_enough = run.count >= MIN_STUCK_READINGS and run.hours >= hours
        if long_enough and not (zero_is_normal and run.value == 0):
            runs.append(run)
        first = index
    return runs


def find_jumps(points, percent):
    if not percent:
        return []
    jumps = []
    for index in range(JUMP_NEEDS, len(points)):
        at, value = points[index]
        before = points[max(index - JUMP_COMPARES_WITH, 0) : index]
        usual = median(earlier for _, earlier in before)
        # A percentage of zero has no meaning, so that case is skipped.
        if usual and abs(value - usual) * 100 > usual * percent:
            jumps.append(Jump(at, value, usual))
    return jumps


@dataclass
class SensorHealth:
    """The result of all checks for one sensor in one period."""

    site: Site
    rule: SensorRule
    interval: timedelta | None  # How often a value should arrive
    expected: int | None  # None when there is no reporting interval
    received: int
    trusted: int  # Received, and at least one reading in the slot looks normal
    stuck: list[StuckRun]
    jumps: list[Jump]
    last_reading: datetime | None
    is_stuck_now: bool
    is_silent: bool
    points: list = field(repr=False)  # [(time, value, looks suspicious)]

    @property
    def parameter(self):
        return self.rule.parameter

    @property
    def missing(self):
        return None if self.expected is None else self.expected - self.received

    @property
    def score(self):
        total = self.received if self.expected is None else self.expected
        # Rounded down, so 100 always means that nothing at all was wrong.
        return int(percentage(self.trusted, total)) if total else None

    @property
    def status(self):
        if self.is_silent or self.is_stuck_now:
            return "attention"  # A problem right now matters more than the score.
        if self.score is None:
            return "unknown"
        if self.score >= HEALTHY_FROM:
            return "healthy"
        return "watch" if self.score >= WATCH_FROM else "attention"


STATUSES = {
    "attention": "Needs attention",
    "watch": "Watch",
    "healthy": "Healthy",
    "unknown": "Not enough data",
}


def count_by_status(sensors):
    """Return {status: number of sensors}, with 0 for a status nobody has."""
    counts = dict.fromkeys(STATUSES, 0)
    for sensor in sensors:
        counts[sensor.status] += 1
    return counts


def check_sensor(site, rule, points, start, end):
    """
    Run every check on one sensor.

    "points" may begin before "start": the earlier values help to judge the
    first readings of the period, but are not counted themselves.
    """
    stuck = [
        run
        for run in find_stuck(points, rule.stuck_hours, rule.zero_is_normal)
        if run.end >= start
    ]
    jumps = [jump for jump in find_jumps(points, rule.jump_percent) if jump.at >= start]
    jump_times = {jump.at for jump in jumps}

    marked = []
    for at, value in points:
        if at >= start:
            suspicious = at in jump_times or any(run.start <= at <= run.end for run in stuck)
            marked.append((at, value, suspicious))
    last = points[-1][0] if points else None

    expected = interval = None
    is_silent = False
    received = len(marked)
    trusted = sum(not suspicious for _, _, suspicious in marked)

    minutes = rule.expected_interval or site.expected_interval
    if minutes:
        interval = timedelta(minutes=minutes)
        first_slot = max((site_start(site) - start) // interval, 0)
        slots = range(first_slot, max((end - start) // interval, first_slot))
        expected = len(slots)
        filled = {(at - start) // interval for at, _, _ in marked}
        normal = {(at - start) // interval for at, _, bad in marked if not bad}
        received = len(filled.intersection(slots))
        trusted = len(normal.intersection(slots))
        if expected:
            is_silent = last is None or end - last > interval * OFFLINE_AFTER_INTERVALS

    return SensorHealth(
        site=site,
        rule=rule,
        interval=interval,
        expected=expected,
        received=received,
        trusted=trusted,
        stuck=stuck,
        jumps=jumps,
        last_reading=last,
        is_stuck_now=bool(stuck) and stuck[-1].end == last,
        is_silent=is_silent,
        points=marked,
    )


def check_sensors(sites, start, end, now=None, parameter=None):
    """
    Return a SensorHealth for every sensor of the active sites, from "start" up
    to, but not including, "end". Give a parameter to check only that one.
    """
    end = min(end, now or timezone.now())
    rules = SensorRule.objects.select_related("parameter")
    if parameter:
        rules = rules.filter(parameter=parameter)
    rules = list(rules)
    codes = [rule.parameter.code for rule in rules]
    sites = list(
        sites.filter(is_active=True)
        .select_related("stp__state")
        .annotate(first_reading=Min("readings__reading_at"))
    )

    # {(site id, code): [(time, value), ...]} in order of time
    points = defaultdict(list)
    lookback = max([24, *(rule.stuck_hours or 0 for rule in rules)])
    rows = Reading.objects.filter(
        site__in=[site.pk for site in sites],
        reading_at__gte=start - timedelta(hours=lookback),
        reading_at__lt=end,
    )
    for site_id, at, *values in (
        rows.order_by("reading_at").values_list("site_id", "reading_at", *codes).iterator()
    ):
        for code, value in zip(codes, values):
            if value is not None:  # Blank means "not measured".
                points[site_id, code].append((at, value))

    sensors = set(points) | known_sensors(sites, codes, end)
    return [
        check_sensor(site, rule, points[site.pk, rule.parameter.code], start, end)
        for site in sites
        for rule in rules
        if (site.pk, rule.parameter.code) in sensors
    ]


def known_sensors(sites, codes, end):
    """Return {(site id, code)} for everything measured recently. See SENSOR_MEMORY."""
    counts = (
        Reading.objects.filter(
            site__in=[site.pk for site in sites],
            reading_at__lt=end,
            reading_at__gte=F("site__last_data_received") - SENSOR_MEMORY,
        )
        .order_by()
        .values("site_id")
        .annotate(**{f"{code}_count": Count(code) for code in codes})
    )
    return {
        (row["site_id"], code)
        for row in counts
        for code in codes
        if row[f"{code}_count"]
    }
