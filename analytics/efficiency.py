"""
Treatment efficiency: how much BOD, COD and TSS each STP removes.

    Efficiency (%) = (inlet value - outlet value) / inlet value x 100

HOW INLET AND OUTLET READINGS ARE MATCHED

1. Only readings of the same STP are compared.
2. Each outlet reading is matched with the inlet reading closest to it in time.
   If two are equally close, the earlier one is used, because water enters the
   plant before it leaves.
3. The two readings must be no further apart than the "matching window". An
   outlet reading with no inlet reading inside the window is left out.
4. Each parameter is matched separately, and both values must be present. A
   missing value is never treated as zero.
5. An inlet value of zero is left out, because dividing by zero has no meaning.

For a period, the efficiency is calculated from the average inlet and average
outlet of the matched readings. This stops one tiny inlet value from distorting
the result. A negative efficiency means the outlet was worse than the inlet.
"""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from readings.models import Reading
from stations.models import Site

EFFICIENCY_PARAMETERS = ["bod", "cod", "tss"]


def calculate_efficiency(inlet, outlet):
    """Return the percentage removed, or None when it cannot be calculated."""
    if inlet is None or outlet is None or inlet == 0:
        return None
    return (inlet - outlet) / inlet * 100


def average(numbers):
    """Return the average of the numbers that exist, or None if there are none."""
    numbers = [number for number in numbers if number is not None]
    return sum(numbers) / len(numbers) if numbers else None


@dataclass
class Pair:
    """An outlet value and the inlet value it was matched with."""

    inlet_time: datetime
    inlet: Decimal
    outlet_time: datetime
    outlet: Decimal

    @property
    def efficiency(self):
        return calculate_efficiency(self.inlet, self.outlet)

    @property
    def minutes_apart(self):
        return int(abs(self.outlet_time - self.inlet_time).total_seconds() // 60)


@dataclass
class Summary:
    """The result for one parameter of one STP over a period."""

    count: int
    inlet: Decimal | None
    outlet: Decimal | None

    @property
    def efficiency(self):
        return calculate_efficiency(self.inlet, self.outlet)


def match_readings(inlets, outlets, window):
    """
    Match outlet values with inlet values. Both are lists of (time, value),
    oldest first. Returns a list of Pair.
    """
    inlet_times = [time for time, _ in inlets]
    pairs = []
    for outlet_time, outlet in outlets:
        # Only the neighbours just before and just after can be the closest.
        position = bisect_left(inlet_times, outlet_time)
        neighbours = inlets[max(position - 1, 0) : position + 1]
        if not neighbours:
            continue
        inlet_time, inlet = min(neighbours, key=lambda item: abs(item[0] - outlet_time))
        if abs(inlet_time - outlet_time) <= window:
            pairs.append(Pair(inlet_time, inlet, outlet_time, outlet))
    return pairs


def summarise(pairs):
    usable = [pair for pair in pairs if pair.efficiency is not None]
    return Summary(
        count=len(usable),
        inlet=average([pair.inlet for pair in usable]),
        outlet=average([pair.outlet for pair in usable]),
    )


def find_pairs(stps, start, end, window_minutes):
    """
    Return {STP id: {parameter code: [Pair, ...]}} for outlet readings taken
    from "start" up to, but not including, "end".
    """
    window = timedelta(minutes=window_minutes)
    # Look a little outside the period, so an outlet reading just after
    # midnight can still find its inlet reading from just before midnight.
    rows = (
        Reading.objects.filter(
            site__stp__in=stps,
            reading_at__gte=start - window,
            reading_at__lt=end + window,
        )
        .order_by("reading_at")
        .values_list(
            "site__stp_id", "site__site_type", "reading_at", *EFFICIENCY_PARAMETERS
        )
    )

    series = defaultdict(list)  # {(STP id, site type, code): [(time, value)]}
    for stp_id, site_type, time, *values in rows:
        if site_type == Site.SiteType.OUTLET and not start <= time < end:
            continue
        for code, value in zip(EFFICIENCY_PARAMETERS, values):
            if value is not None:
                series[stp_id, site_type, code].append((time, value))

    result = defaultdict(lambda: {code: [] for code in EFFICIENCY_PARAMETERS})
    for (stp_id, site_type, code), outlets in list(series.items()):
        if site_type == Site.SiteType.OUTLET:
            inlets = series.get((stp_id, Site.SiteType.INLET, code), [])
            result[stp_id][code] = match_readings(inlets, outlets, window)
    return result


def efficiency_by_stp(stps, start, end, window_minutes):
    """Return one row for each STP: {"stp", "summaries", "overall"}."""
    stps = list(stps)
    pairs = find_pairs(stps, start, end, window_minutes)
    rows = []
    for stp in stps:
        summaries = {
            code: summarise(pairs[stp.pk][code]) for code in EFFICIENCY_PARAMETERS
        }
        overall = average([summary.efficiency for summary in summaries.values()])
        rows.append({"stp": stp, "summaries": summaries, "overall": overall})
    return rows
