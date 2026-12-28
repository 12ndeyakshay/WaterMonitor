"""
Compares readings with the limits and creates or updates alerts.

- create_alerts:     many new readings at once (file uploads)
- update_alerts_for: one reading that was just added or edited
- check_all_readings: older readings, when a Super Admin asks for it
"""

from decimal import Decimal

from django.db import transaction

from readings.models import Reading

from .models import Alert, AlertEvent, ParameterThreshold, plain_number


def load_limits():
    """Return the limits in use as {(parameter code, site type, STP id): limit}."""
    limits = ParameterThreshold.objects.filter(is_active=True).select_related("parameter")
    return {
        (limit.parameter.code, limit.site_type, limit.stp_id): limit for limit in limits
    }


def find_breaches(reading, limits):
    """Return (value, limit) for every value outside its limit."""
    site = reading.site
    breaches = []
    for code in Reading.PARAMETER_FIELDS:
        value = getattr(reading, code)
        # A limit for this STP comes before the limit for all STPs.
        limit = limits.get((code, site.site_type, site.stp_id)) or limits.get(
            (code, site.site_type, None)
        )
        if value is None or limit is None:
            continue
        value = Decimal(str(value))
        if not limit.allows(value):
            breaches.append((value, limit))
    return breaches


def create_alerts(readings, skip=frozenset()):
    """
    Create an open alert for every breach and return how many were created.

    "skip" holds (reading id, parameter id) pairs that already have an alert.
    """
    limits = load_limits()
    if not limits:
        return 0
    alerts = [
        Alert(
            reading=reading,
            parameter=limit.parameter,
            observed_value=value,
            min_allowed=limit.min_value,
            max_allowed=limit.max_value,
        )
        for reading in readings
        for value, limit in find_breaches(reading, limits)
        if (reading.pk, limit.parameter_id) not in skip
    ]
    with transaction.atomic():
        Alert.objects.bulk_create(alerts, batch_size=500)
        AlertEvent.objects.bulk_create(
            [
                AlertEvent(alert=alert, status=Alert.Status.OPEN, is_automatic=True)
                for alert in alerts
            ],
            batch_size=500,
        )
    return len(alerts)


def update_alerts_for(reading):
    """
    Bring the alerts of one saved reading up to date.

    - A new breach opens an alert.
    - A corrected value that is still outside the limit reopens the alert.
    - A value that is now within the limit resolves the alert.
    """
    with transaction.atomic():
        existing = {alert.parameter_id: alert for alert in reading.alerts.all()}
        create_alerts([reading], skip={(reading.pk, key) for key in existing})
        if not existing:
            return

        breaches = {
            limit.parameter_id: (value, limit)
            for value, limit in find_breaches(reading, load_limits())
        }
        for parameter_id, alert in existing.items():
            if parameter_id not in breaches:
                if alert.status != Alert.Status.RESOLVED:
                    alert.change_status(
                        Alert.Status.RESOLVED,
                        note="The reading was edited and is no longer outside a limit.",
                    )
                continue

            value, limit = breaches[parameter_id]
            closed_by_system = (
                alert.status == Alert.Status.RESOLVED and alert.events.last().is_automatic
            )
            if value != alert.observed_value or closed_by_system:
                note = (
                    f"The value was edited from {alert.observed} to {plain_number(value)}."
                    if value != alert.observed_value
                    else "The reading was edited and is outside the limit again."
                )
                alert.observed_value = value
                alert.min_allowed = limit.min_value
                alert.max_allowed = limit.max_value
                alert.change_status(Alert.Status.OPEN, note=note)


def check_all_readings():
    """
    Compare every saved reading with the current limits.

    Only adds missing alerts. Existing alerts, with the limits that applied at
    the time, are left as they are.
    """
    skip = set(Alert.objects.values_list("reading_id", "parameter_id"))
    readings = Reading.objects.select_related("site").iterator(chunk_size=2000)
    return create_alerts(readings, skip)
