from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse

from core.models import TimeStampedModel
from readings.models import Parameter, Reading
from stations.models import STP, Site


def plain_number(number):
    """Show 30.000 as 30, and 6.500 as 6.5."""
    return f"{number.normalize():f}"


def describe_range(minimum, maximum):
    if minimum is None:
        return f"at most {plain_number(maximum)}"
    if maximum is None:
        return f"at least {plain_number(minimum)}"
    return f"{plain_number(minimum)} to {plain_number(maximum)}"


def limit_field(label):
    return models.DecimalField(
        label,
        max_digits=17,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )


class ParameterThreshold(TimeStampedModel):
    """
    The allowed range for one parameter at inlets or at outlets.

    The project ships without any limits, because they depend on the standard
    or consent that applies to each plant. Super Admins enter them.
    """

    parameter = models.ForeignKey(
        Parameter, on_delete=models.PROTECT, related_name="thresholds"
    )
    site_type = models.CharField(max_length=10, choices=Site.SiteType.choices)
    stp = models.ForeignKey(
        STP,
        verbose_name="STP",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="thresholds",
        help_text="A limit for one STP replaces the limit for all STPs.",
    )
    min_value = limit_field("lowest allowed value")
    max_value = limit_field("highest allowed value")
    source = models.CharField(
        "source of this limit",
        max_length=200,
        blank=True,
        help_text="For example the standard or consent order it comes from.",
    )
    is_active = models.BooleanField("in use", default=True)

    class Meta:
        verbose_name = "limit"
        ordering = ["parameter__sort_order", "site_type", "stp__name"]
        # Two rules, because a database never treats two empty STPs as equal.
        constraints = [
            models.UniqueConstraint(
                fields=["parameter", "site_type"],
                condition=Q(stp__isnull=True),
                name="one_general_limit",
                violation_error_message=(
                    "A limit for all STPs already exists for this parameter and site type."
                ),
            ),
            models.UniqueConstraint(
                fields=["parameter", "site_type", "stp"],
                condition=Q(stp__isnull=False),
                name="one_limit_per_stp",
                violation_error_message=(
                    "This STP already has a limit for this parameter and site type."
                ),
            ),
        ]

    def __str__(self):
        place = self.stp.name if self.stp else "all STPs"
        return f"{self.parameter.name}, {self.get_site_type_display()}, {place}"

    @property
    def allowed_range(self):
        return describe_range(self.min_value, self.max_value)

    def clean(self):
        if self.min_value is None and self.max_value is None:
            raise ValidationError("Enter a lowest value, a highest value, or both.")
        if None not in (self.min_value, self.max_value) and self.min_value > self.max_value:
            raise ValidationError(
                {"max_value": "The highest value must not be below the lowest value."}
            )

    def allows(self, value):
        """A value exactly on the limit is allowed."""
        if self.min_value is not None and value < self.min_value:
            return False
        return self.max_value is None or value <= self.max_value


class AlertQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Operators see alerts of their assigned STPs; other roles see all."""
        if user.is_operator:
            return self.filter(reading__site__stp__operators=user)
        return self


class Alert(TimeStampedModel):
    """One measured value that was outside its allowed range."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        RESOLVED = "resolved", "Resolved"

    reading = models.ForeignKey(Reading, on_delete=models.CASCADE, related_name="alerts")
    parameter = models.ForeignKey(
        Parameter, on_delete=models.PROTECT, related_name="alerts"
    )
    # Copies, so the alert still shows what applied at the time if the limit
    # is changed or deleted later.
    observed_value = models.DecimalField(max_digits=17, decimal_places=3)
    min_allowed = limit_field("lowest allowed value")
    max_allowed = limit_field("highest allowed value")
    status = models.CharField(
        max_length=15, choices=Status.choices, default=Status.OPEN, db_index=True
    )

    objects = AlertQuerySet.as_manager()

    class Meta:
        ordering = ["-reading__reading_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["reading", "parameter"], name="one_alert_per_reading_value"
            )
        ]

    def __str__(self):
        return f"{self.parameter.name} at {self.reading}"

    def get_absolute_url(self):
        return reverse("alerts:alert_detail", args=[self.pk])

    @property
    def observed(self):
        return plain_number(self.observed_value)

    @property
    def allowed_range(self):
        return describe_range(self.min_allowed, self.max_allowed)

    @property
    def next_statuses(self):
        """The statuses a person may choose from here."""
        return {
            self.Status.OPEN: [self.Status.ACKNOWLEDGED, self.Status.RESOLVED],
            self.Status.ACKNOWLEDGED: [self.Status.RESOLVED],
        }.get(self.status, [])

    def change_status(self, status, user=None, note=""):
        """Save a new status and add it to the history. No user means "system"."""
        self.status = status
        self.save()
        self.events.create(status=status, user=user, note=note)


class AlertEvent(models.Model):
    """One step in the history of an alert."""

    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=15, choices=Alert.Status.choices)
    # Empty when the system made the change by itself.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="alert_events",
    )
    is_automatic = models.BooleanField(default=False, editable=False)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField("time", auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"{self.get_status_display()}: {self.alert}"

    def save(self, *args, **kwargs):
        if self.pk is None:
            self.is_automatic = self.user is None
        super().save(*args, **kwargs)
