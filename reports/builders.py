"""
The nine reports.

Each "build_..." function receives the validated filter form and returns a
Report: columns, rows and summary numbers. It does not know whether the result
becomes a web page, an Excel file, a CSV file or a PDF.

To add a report, write one function and add it to REPORT_TYPES at the end.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Avg, Count, DateField, Max
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone
from django.utils.timesince import timesince

from alerts.models import Alert
from analytics.availability import availability_by_site, percentage
from analytics.efficiency import EFFICIENCY_PARAMETERS, average, efficiency_by_stp
from analytics.forms import WindowField
from readings.models import Parameter, Reading, RefusedDuplicate
from stations.models import STP, Site
from trust.checks import STATUSES, check_sensors, count_by_status
from trust.forms import MAX_DAYS as MAX_SENSOR_DAYS

MAX_ROWS = 50_000


class ReportTooLarge(Exception):
    """The filters select more rows than one report can hold."""


@dataclass
class Column:
    name: str
    numeric: bool = True
    width: float = 1.2  # Compared with the other columns. Used in the PDF.


@dataclass
class Report:
    columns: list[Column]
    rows: list[list]
    summary: list[tuple]  # [(label, value), ...]
    notes: list[str] = field(default_factory=list)


STP_COLUMN = Column("STP", numeric=False, width=4)
STATE_COLUMN = Column("State", numeric=False, width=3)
TYPE_COLUMN = Column("Site type", numeric=False, width=1.2)
TIME_COLUMN = Column("Time (IST)", numeric=False, width=2.4)


def rounded(number, places=2):
    return None if number is None else round(number, places)


def parameter_column(parameter):
    # "Temperature" and "Totalizer" need more room than "BOD".
    return Column(str(parameter), width=1.5 if len(parameter.name) > 8 else 1.2)


def check_size(queryset):
    if queryset.count() > MAX_ROWS:
        raise ReportTooLarge


def chosen_parameters(form, codes=None):
    """The chosen parameter, or every parameter this report can show."""
    parameters = Parameter.objects.filter(code__in=codes or Reading.PARAMETER_FIELDS)
    chosen = form.cleaned_data.get("parameter")
    return [chosen] if chosen else list(parameters)


def chosen_readings(form):
    readings = Reading.objects.filter(
        site__in=form.chosen_sites(), reading_at__gte=form.start, reading_at__lt=form.end
    )
    parameter = form.cleaned_data.get("parameter")
    if parameter:
        readings = readings.filter(**{f"{parameter.code}__isnull": False})
    return readings


def chosen_exceedances(form):
    """
    Values that were outside their limit. They come from the alerts, so each is
    judged by the limit that applied when its alert opened.
    """
    alerts = Alert.objects.filter(
        reading__site__in=form.chosen_sites(),
        reading__reading_at__gte=form.start,
        reading__reading_at__lt=form.end,
    ).select_related("reading__site__stp", "parameter")
    parameter = form.cleaned_data.get("parameter")
    if parameter:
        alerts = alerts.filter(parameter=parameter)
    check_size(alerts)
    # Skip alerts whose reading was corrected later: that value never happened.
    return [
        alert
        for alert in alerts
        if getattr(alert.reading, alert.parameter.code) == alert.observed_value
    ]


def count_duplicates(form):
    """Return {site id: readings that were sent again and refused}."""
    return Counter(
        RefusedDuplicate.objects.filter(
            site__in=form.chosen_sites().filter(is_active=True),
            reading_at__gte=form.start,
            reading_at__lt=form.end,
        ).values_list("site_id", flat=True)
    )


# 1 and 2. Daily and monthly STP reports


def averages_report(form, period_column, period):
    """One row for each period and site, with the average of each parameter."""
    parameters = chosen_parameters(form)
    # The totalizer is a running counter, so its average would mean nothing.
    calculations = {
        f"result_{parameter.code}": (Max if parameter.code == "totalizer" else Avg)(
            parameter.code
        )
        for parameter in parameters
    }
    groups = (
        chosen_readings(form)
        .annotate(period=period)
        .values("period", "site_id")
        .annotate(readings=Count("pk"), **calculations)
        .order_by("period", "site__stp__name", "site__stp__code", "site__site_type")
    )
    check_size(groups)
    groups = list(groups)
    sites = {site.pk: site for site in form.chosen_sites().select_related("stp")}
    rows = [
        [
            group["period"],
            str(sites[group["site_id"]].stp),
            sites[group["site_id"]].get_site_type_display(),
            group["readings"],
            *[rounded(group[name]) for name in calculations],
        ]
        for group in groups
    ]
    return Report(
        columns=[
            period_column,
            STP_COLUMN,
            TYPE_COLUMN,
            Column("Readings"),
            *[parameter_column(parameter) for parameter in parameters],
        ],
        rows=rows,
        summary=[
            ("Total readings", sum(group["readings"] for group in groups)),
            ("Sites with readings", len({group["site_id"] for group in groups})),
            (f"{period_column.name}s with readings", len({row[0] for row in rows})),
        ],
        notes=[
            "Values are averages of the readings that have a value. The totalizer "
            "is a running counter, so its highest value is shown instead."
        ],
    )


def build_daily(form):
    return averages_report(
        form, Column("Day", numeric=False, width=1.8), TruncDate("reading_at")
    )


def build_monthly(form):
    report = averages_report(
        form,
        Column("Month", numeric=False, width=1.6),
        TruncMonth("reading_at", output_field=DateField()),
    )
    for row in report.rows:
        row[0] = f"{row[0]:%b %Y}"
    report.notes.append(
        "A month that is only partly inside the chosen dates covers those days only."
    )
    return report


# 3. State-wise STP report


def build_states(form):
    stps = list(form.chosen_stps())
    stps_by_state = defaultdict(list)
    for stp in stps:
        stps_by_state[stp.state].append(stp)

    sites = Counter(form.chosen_sites().values_list("stp_id", flat=True))
    readings = Counter(chosen_readings(form).values_list("site__stp_id", flat=True))
    exceedances = Counter(alert.reading.site.stp_id for alert in chosen_exceedances(form))
    efficiency = {
        row["stp"].pk: row["overall"]
        for row in efficiency_by_stp(stps, form.start, form.end, WindowField.DEFAULT)
    }
    expected, received = Counter(), Counter()
    for result in availability_by_site(form.chosen_sites(), form.start, form.end):
        expected[result.site.stp_id] += result.expected or 0
        received[result.site.stp_id] += result.received or 0

    rows = []
    for state, group in sorted(stps_by_state.items(), key=lambda item: item[0].name):
        ids = [stp.pk for stp in group]

        def total(counter):
            return sum(counter[pk] for pk in ids)

        rows.append(
            [
                state.name,
                len(group),
                sum(stp.status == STP.Status.OPERATIONAL for stp in group),
                sum(stp.capacity_mld for stp in group),
                total(sites),
                total(readings),
                total(exceedances),
                rounded(average([efficiency[pk] for pk in ids]), 1),
                rounded(percentage(total(received), total(expected)), 1),
            ]
        )
    return Report(
        columns=[
            STATE_COLUMN,
            Column("STPs"),
            Column("Operational STPs"),
            Column("Capacity (MLD)"),
            Column("Sites"),
            Column("Readings"),
            Column("Values outside limits"),
            Column("Average efficiency (%)"),
            Column("Data availability (%)"),
        ],
        rows=rows,
        summary=[
            ("States", len(rows)),
            ("STPs", len(stps)),
            ("Total capacity (MLD)", sum(stp.capacity_mld for stp in stps)),
            ("Total readings", sum(readings.values())),
            ("Values outside limits", sum(exceedances.values())),
        ],
        notes=[
            "Average efficiency is the average of the state's STPs over BOD, COD and "
            "TSS, using readings matched within 1 hour.",
            "STP, capacity and site numbers describe the present, not the chosen dates.",
        ],
    )


# 4. Inlet/Outlet report


def build_inlet_outlet(form):
    parameters = chosen_parameters(form, INLET_OUTLET_PARAMETERS)
    calculations = {}
    for parameter in parameters:
        calculations[f"average_{parameter.code}"] = Avg(parameter.code)
        calculations[f"count_{parameter.code}"] = Count(parameter.code)
    results = {
        (group["site__stp_id"], group["site__site_type"]): group
        for group in chosen_readings(form)
        .values("site__stp_id", "site__site_type")
        .annotate(**calculations)
        .order_by()
    }

    rows = []
    for stp in form.chosen_stps():
        inlet = results.get((stp.pk, Site.SiteType.INLET), {})
        outlet = results.get((stp.pk, Site.SiteType.OUTLET), {})
        for parameter in parameters:
            counts = [side.get(f"count_{parameter.code}", 0) for side in (inlet, outlet)]
            if not any(counts):
                continue
            values = [side.get(f"average_{parameter.code}") for side in (inlet, outlet)]
            change = None if None in values else values[1] - values[0]
            rows.append(
                [
                    str(stp),
                    str(parameter),
                    counts[0],
                    rounded(values[0]),
                    counts[1],
                    rounded(values[1]),
                    rounded(change),
                ]
            )
    return Report(
        columns=[
            STP_COLUMN,
            Column("Parameter", numeric=False, width=2),
            Column("Inlet readings"),
            Column("Inlet average"),
            Column("Outlet readings"),
            Column("Outlet average"),
            Column("Outlet minus inlet"),
        ],
        rows=rows,
        summary=[
            ("STPs with readings", len({row[0] for row in rows})),
            ("Inlet values", sum(row[2] for row in rows)),
            ("Outlet values", sum(row[4] for row in rows)),
        ],
        notes=[
            "These are averages of all readings, whether or not they were taken at the "
            "same time. For percentage reduction, use the Treatment Efficiency Report, "
            "which only compares readings taken close together."
        ],
    )


# 5. Water quality report


def build_water_quality(form):
    parameters = chosen_parameters(form)
    readings = chosen_readings(form)
    check_size(readings)
    site_names = {
        site.pk: (str(site.stp), site.get_site_type_display())
        for site in form.chosen_sites().select_related("stp")
    }
    rows = [
        [reading_at, *site_names[site_id], *values]
        for reading_at, site_id, *values in readings.order_by(
            "reading_at", "site__stp__name", "site__site_type"
        ).values_list("reading_at", "site_id", *[item.code for item in parameters])
    ]
    return Report(
        columns=[
            TIME_COLUMN,
            STP_COLUMN,
            TYPE_COLUMN,
            *[parameter_column(parameter) for parameter in parameters],
        ],
        rows=rows,
        summary=[
            ("Total readings", len(rows)),
            ("Sites with readings", len({(row[1], row[2]) for row in rows})),
            ("First reading", rows[0][0] if rows else None),
            ("Last reading", rows[-1][0] if rows else None),
        ],
        notes=["A dash or an empty cell means the value was not measured."],
    )


# 6. Treatment efficiency report


def build_efficiency(form):
    parameters = chosen_parameters(form, EFFICIENCY_PARAMETERS)
    results = efficiency_by_stp(
        form.chosen_stps(), form.start, form.end, form.cleaned_data["window"]
    )
    rows = []
    reductions = defaultdict(list)
    for result in results:
        for parameter in parameters:
            summary = result["summaries"][parameter.code]
            if summary.count:
                reductions[parameter.name].append(summary.efficiency)
                rows.append(
                    [
                        str(result["stp"]),
                        result["stp"].state.name,
                        str(parameter),
                        summary.count,
                        rounded(summary.inlet),
                        rounded(summary.outlet),
                        rounded(summary.efficiency, 1),
                    ]
                )
    return Report(
        columns=[
            STP_COLUMN,
            STATE_COLUMN,
            Column("Parameter", numeric=False, width=2),
            Column("Matched readings"),
            Column("Inlet average"),
            Column("Outlet average"),
            Column("Reduction (%)"),
        ],
        rows=rows,
        summary=[
            ("STPs with results", len({row[0] for row in rows})),
            ("STPs without matched readings", len(results) - len({row[0] for row in rows})),
            *[
                (f"Average {parameter.name} reduction (%)",
                 rounded(average(reductions[parameter.name]), 1))
                for parameter in parameters
            ],
        ],
        notes=[
            "Reduction (%) = (inlet - outlet) / inlet x 100. Each outlet reading is "
            "compared with the closest inlet reading of the same STP, within the "
            "matching window. A negative result means the outlet was worse.",
        ],
    )


# 7. Parameter exceedance report


def build_exceedance(form):
    alerts = chosen_exceedances(form)
    statuses = Counter(alert.status for alert in alerts)
    return Report(
        columns=[
            TIME_COLUMN,
            STP_COLUMN,
            TYPE_COLUMN,
            Column("Parameter", numeric=False, width=2),
            Column("Observed value"),
            Column("Allowed range", numeric=False, width=2),
            Column("Alert status", numeric=False, width=1.6),
        ],
        rows=[
            [
                alert.reading.reading_at,
                str(alert.reading.site.stp),
                alert.reading.site.get_site_type_display(),
                str(alert.parameter),
                Decimal(alert.observed),  # Shows 30 instead of 30.000
                alert.allowed_range,
                alert.get_status_display(),
            ]
            for alert in alerts
        ],
        summary=[
            ("Values outside limits", len(alerts)),
            ("STPs affected", len({alert.reading.site.stp_id for alert in alerts})),
            *[(label, statuses[status]) for status, label in Alert.Status.choices],
        ],
        notes=[
            "Based on the limits entered under Limits, as they were when each alert "
            "opened. Values without a limit are not judged, and readings that were "
            "corrected later are left out.",
        ],
    )


# 8. Data availability report


def build_availability(form):
    results = availability_by_site(form.chosen_sites(), form.start, form.end)
    duplicates = count_duplicates(form)
    now = timezone.now()
    rows = []
    for result in results:
        site = result.site
        state_now = STATUS_NAMES[result.status]
        if result.status == "offline" and site.last_data_received:
            # timesince uses a special space that some fonts cannot show.
            age = timesince(site.last_data_received, now).replace("\xa0", " ")
            state_now = f"Offline, last reading {age} ago"
        rows.append(
            [
                str(site.stp),
                site.get_site_type_display(),
                site.get_expected_interval_display() or "Not set",
                result.expected,
                result.received,
                result.missing,
                rounded(result.percent, 1),
                duplicates[site.pk],
                site.last_data_received,
                state_now,
            ]
        )
    expected = sum(result.expected or 0 for result in results)
    received = sum(result.received or 0 for result in results)
    return Report(
        columns=[
            STP_COLUMN,
            TYPE_COLUMN,
            Column("Interval", numeric=False, width=2),
            Column("Expected"),
            Column("Received"),
            Column("Missing"),
            Column("Availability (%)", width=1.5),
            Column("Duplicates refused", width=1.4),
            Column("Last reading (IST)", numeric=False, width=2.4),
            Column("Status now", numeric=False, width=2.8),
        ],
        rows=rows,
        summary=[
            ("Active sites", len(rows)),
            ("Offline now", sum(result.status == "offline" for result in results)),
            ("Expected", expected),
            ("Received", received),
            ("Missing", expected - received),
            ("Availability (%)", rounded(percentage(received, expected), 1)),
            ("Duplicates refused", sum(duplicates[result.site.pk] for result in results)),
        ],
        notes=[
            "Received counts the reporting slots that have at least one reading. Sites "
            "without an expected interval get no percentage.",
            DUPLICATES_NOTE,
            "Last reading and status describe the present, not the chosen dates.",
        ],
    )


# 9. Data quality report


def build_quality(form):
    sensors = check_sensors(
        form.chosen_sites(),
        form.start,
        form.end,
        parameter=form.cleaned_data.get("parameter"),
    )
    # The sensors that need attention come first.
    order = list(STATUSES)
    sensors.sort(key=lambda sensor: (order.index(sensor.status), sensor.score or 0))
    counts = count_by_status(sensors)
    scores = [sensor.score for sensor in sensors if sensor.score is not None]
    rows = []
    for sensor in sensors:
        problem_now = "Silent" if sensor.is_silent else "Stuck" if sensor.is_stuck_now else None
        longest = max((run.hours for run in sensor.stuck), default=None)
        rows.append(
            [
                str(sensor.site.stp),
                sensor.site.get_site_type_display(),
                str(sensor.parameter),
                sensor.score,
                STATUSES[sensor.status],
                problem_now,
                sensor.expected,
                sensor.received,
                sensor.missing,
                rounded(longest, 1),
                len(sensor.jumps),
                sensor.last_reading,
            ]
        )
    return Report(
        columns=[
            STP_COLUMN,
            TYPE_COLUMN,
            Column("Parameter", numeric=False, width=2),
            Column("Score (0-100)"),
            Column("Status", numeric=False, width=2),
            Column("Problem", numeric=False, width=1.4),
            Column("Expected", width=1.4),
            Column("Received", width=1.4),
            Column("Missing"),
            Column("Longest same value (hours)", width=1.5),
            Column("Sudden changes", width=1.4),
            Column("Last value (IST)", numeric=False, width=2.4),
        ],
        rows=rows,
        summary=[
            ("Sensors", len(sensors)),
            *[(label, counts[status]) for status, label in STATUSES.items()],
            ("Average score", rounded(sum(scores) / len(scores), 1) if scores else None),
            ("Duplicates refused", sum(count_duplicates(form).values())),
        ],
        notes=[
            "A sensor is one parameter at one active site. Score = slots with a "
            "normal-looking reading / expected slots x 100. Without an expected "
            "interval, the score is the share of received readings that look normal.",
            "Suspicious does not mean wrong. It means that a person should have a look. "
            "The limits of the checks are set under Sensor health > Check settings.",
            "Problem shows a sensor that was silent or stuck at the end of the period.",
            f"{DUPLICATES_NOTE} The Data Availability Report counts them for each site.",
        ],
    )


DUPLICATES_NOTE = (
    "Duplicates refused are readings that were sent again for a site and time that "
    "already had one. They were not saved."
)
STATUS_NAMES = {"online": "Online", "offline": "Offline", "unscheduled": "No schedule"}
INLET_OUTLET_PARAMETERS = [
    code for code in Reading.PARAMETER_FIELDS if code != "totalizer"
]


@dataclass
class ReportType:
    """Describes one report for the list page and its filter form."""

    slug: str  # Used in the web address and the file name
    title: str
    description: str
    icon: str
    build: Callable
    # Filters besides the dates, state and STP, which every report has.
    extra_filters: tuple = ("site", "parameter")
    parameters: list = field(default_factory=lambda: Reading.PARAMETER_FIELDS)
    max_days: int = 366


REPORT_TYPES = {
    report.slug: report
    for report in [
        ReportType(
            "daily", "Daily STP Report",
            "Average values for each site and day.",
            "calendar-day", build_daily,
        ),
        ReportType(
            "monthly", "Monthly STP Report",
            "Average values for each site and month.",
            "calendar-month", build_monthly,
        ),
        ReportType(
            "state-wise", "State-wise STP Report",
            "STPs, capacity, readings and performance of each state.",
            "map", build_states, extra_filters=(),
        ),
        ReportType(
            "inlet-outlet", "Inlet/Outlet Report",
            "Average inlet and outlet values of each STP, side by side.",
            "arrow-left-right", build_inlet_outlet,
            extra_filters=("parameter",), parameters=INLET_OUTLET_PARAMETERS,
        ),
        ReportType(
            "water-quality", "Water Quality Report",
            "Every reading with all its measured values.",
            "moisture", build_water_quality,
        ),
        ReportType(
            "efficiency", "Treatment Efficiency Report",
            "How much BOD, COD and TSS each STP removes.",
            "graph-down-arrow", build_efficiency,
            extra_filters=("parameter", "window"), parameters=EFFICIENCY_PARAMETERS,
        ),
        ReportType(
            "exceedance", "Parameter Exceedance Report",
            "Values outside the configured limits.",
            "exclamation-triangle", build_exceedance,
        ),
        ReportType(
            "availability", "Data Availability Report",
            "Expected, received and missing readings of each site.",
            "broadcast", build_availability, extra_filters=("site",),
        ),
        ReportType(
            "data-quality", "Data Quality Report",
            "Health score and suspicious readings of each sensor.",
            "heart-pulse", build_quality, max_days=MAX_SENSOR_DAYS,
        ),
    ]
}
