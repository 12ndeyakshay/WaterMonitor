"""
Collects the numbers for the dashboard.

Which filter affects what:
- State, STP, category and capacity choose the STPs, and so affect everything.
- Site type affects the sites, readings and alerts.
- The date range affects readings, alerts and efficiency. STP and site totals,
  online/offline and "today" always describe the present.
- Sensor health always covers the last days, like the Sensor health page.
"""

from collections import Counter
from datetime import datetime, time, timedelta

from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from alerts.models import Alert
from analytics.availability import site_status
from analytics.efficiency import EFFICIENCY_PARAMETERS, efficiency_by_stp
from analytics.forms import WindowField
from readings.models import Reading
from stations.models import STP, Site
from trust.checks import check_sensors, count_by_status
from trust.forms import SensorListForm

SITE_STATUSES = [
    ("online", "Online"),
    ("offline", "Offline"),
    ("unscheduled", "No schedule"),
    ("inactive", "Not monitored"),
]


def sensor_health(stps, site_type=""):
    """
    Count the sensors by health, over the same days as the Sensor health page
    shows at first. The dates above the dashboard are not used: a sensor that was
    stuck last month says nothing about today's readings.
    """
    sites = Site.objects.filter(stp__in=stps)
    if site_type:
        sites = sites.filter(site_type=site_type)
    days = SensorListForm.default_days
    midnight = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
    sensors = check_sensors(sites, midnight - timedelta(days=days - 1), timezone.now())
    return {"days": days, "total": len(sensors), "counts": count_by_status(sensors)}


def build_dashboard(stps, start, end, site_type=""):
    """
    Return {"cards": {...}, "charts": [...]} for the chosen STPs, from "start"
    up to, but not including, "end".
    """
    stps = list(stps)
    sites = Site.objects.filter(stp__in=stps)
    if site_type:
        sites = sites.filter(site_type=site_type)
    sites = list(sites)
    now = timezone.now()
    # The current status of each site, used by the cards and the first chart.
    statuses = {
        site: site_status(site, now) if site.is_active else "inactive" for site in sites
    }

    all_readings = Reading.objects.filter(site__in=sites)
    readings = all_readings.filter(reading_at__gte=start, reading_at__lt=end)
    totals = Counter(statuses.values())
    cards = {
        "stps": len(stps),
        "active_stps": sum(stp.status == STP.Status.OPERATIONAL for stp in stps),
        "sites": len(sites),
        "online_sites": totals["online"],
        "offline_sites": totals["offline"],
        "readings": readings.count(),
        "todays_readings": all_readings.filter(
            reading_at__date=timezone.localdate()
        ).count(),
        "alerts": Alert.objects.filter(
            reading__site__in=sites,
            reading__reading_at__gte=start,
            reading__reading_at__lt=end,
        )
        .exclude(status=Alert.Status.RESOLVED)
        .count(),
    }

    efficiency = efficiency_by_stp(stps, start, end, WindowField.DEFAULT)
    charts = [
        status_chart(stps, statuses),
        state_chart(stps),
        *[comparison_chart(code, efficiency, site_type) for code in EFFICIENCY_PARAMETERS],
        efficiency_chart(efficiency, site_type),
        daily_chart(readings, start, end),
    ]
    return {"cards": cards, "charts": charts}


# Each function below returns one chart in the same simple form, which
# static/js/dashboard.js draws:
#   labels: the names along the axis
#   series: a list of {"key", "name", "values"}, one value for each label
#   empty:  the text to show when there is nothing to draw


def chart(chart_id, title, note, kind, label_heading, labels, series, empty):
    return {
        "id": chart_id,
        "title": title,
        "note": note,
        "kind": kind,
        "label_heading": label_heading,
        "labels": labels,
        "series": series,
        "empty": empty,
    }


def rounded(number):
    return None if number is None else round(float(number), 1)


def status_chart(stps, statuses):
    counts = {stp.pk: Counter() for stp in stps}
    for site, status in statuses.items():
        counts[site.stp_id][status] += 1
    # STPs with the most offline sites come first.
    shown = sorted(
        (stp for stp in stps if counts[stp.pk]),
        key=lambda stp: (-counts[stp.pk]["offline"], stp.name),
    )
    return chart(
        "status",
        "Monitoring status by STP",
        "Number of sites right now. STPs with offline sites come first.",
        "stacked",
        "STP",
        [stp.name for stp in shown],
        [
            {"key": key, "name": name, "values": [counts[stp.pk][key] for stp in shown]}
            for key, name in SITE_STATUSES
        ],
        "No monitoring sites to show.",
    )


def state_chart(stps):
    counts = Counter(stp.state.name for stp in stps)
    rows = sorted(counts.items(), key=lambda row: (-row[1], row[0]))
    return chart(
        "states",
        "STPs by state",
        "Number of STPs.",
        "bar",
        "State",
        [name for name, _ in rows],
        [{"key": "count", "name": "STPs", "values": [count for _, count in rows]}],
        "No STPs to show.",
    )


def comparison_chart(code, efficiency, site_type):
    rows = [row for row in efficiency if row["summaries"][code].count]
    rows.sort(key=lambda row: -row["summaries"][code].outlet)
    series = [
        {
            "key": key,
            "name": name,
            "values": [rounded(getattr(row["summaries"][code], key)) for row in rows],
        }
        for key, name in Site.SiteType.choices
        if site_type in ("", key)
    ]
    # With one site type there is no legend, so the title must name it.
    shown = Site.SiteType(site_type).label if site_type else "Inlet and outlet"
    return chart(
        code,
        f"{shown} {code.upper()}",
        "Average of matched readings, in mg/L. Highest outlet values come first.",
        "bar",
        "STP",
        [row["stp"].name for row in rows],
        series,
        "No matched inlet and outlet readings in this period.",
    )


def efficiency_chart(efficiency, site_type):
    empty = "No matched inlet and outlet readings in this period."
    if site_type:
        # A reduction needs both ends of the plant.
        efficiency = []
        empty = "Efficiency needs both inlet and outlet. Set the site type to Any type."
    rows = [row for row in efficiency if row["overall"] is not None]
    rows.sort(key=lambda row: row["overall"])
    return chart(
        "efficiency",
        "Treatment efficiency by STP",
        "Percentage removed between inlet and outlet. Lowest average comes first.",
        "bar",
        "STP",
        [row["stp"].name for row in rows],
        [
            {
                "key": f"{code}_removed",
                "name": f"{code.upper()} (%)",
                "values": [rounded(row["summaries"][code].efficiency) for row in rows],
            }
            for code in EFFICIENCY_PARAMETERS
        ],
        empty,
    )


def daily_chart(readings, start, end):
    counts = dict(
        readings.annotate(day=TruncDate("reading_at"))
        .values("day")
        .annotate(count=Count("pk"))
        .order_by("day")
        .values_list("day", "count")
    )
    # Days without readings must show as zero, not disappear.
    first = timezone.localdate(start)
    days = [first + timedelta(days=number) for number in range((end - start).days)]
    return chart(
        "daily",
        "Readings per day",
        "Number of readings from the chosen sites.",
        "line",
        "Date",
        [f"{day:%d %b %Y}" for day in days] if counts else [],
        [
            {
                "key": "count",
                "name": "Readings",
                "values": [counts.get(day, 0) for day in days] if counts else [],
            }
        ],
        "No readings in this period.",
    )
