from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse

from core.models import TimeStampedModel

code_validator = RegexValidator(
    r"^[A-Za-z0-9_-]+\Z", "Use only letters, numbers, hyphens and underscores."
)


class State(models.Model):
    """An Indian state or union territory. A migration fills this table."""

    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class STPQuerySet(models.QuerySet):
    def visible_to(self, user):
        """
        Super Admins and viewers see all STPs. Other roles see only the STPs
        assigned to them. The rule itself is "stp_rule" in accounts/models.py.
        """
        return self.filter(user.stp_rule())


class STP(TimeStampedModel):
    """A Sewage Treatment Plant."""

    class Category(models.TextChoices):
        NGP = "ngp", "NGP"
        NON_NGP = "non_ngp", "Non-NGP"

    class Status(models.TextChoices):
        OPERATIONAL = "operational", "Operational"
        MAINTENANCE = "maintenance", "Under maintenance"
        CLOSED = "closed", "Not operational"

    name = models.CharField("STP name", max_length=150)
    code = models.CharField(
        "STP code",
        max_length=30,
        unique=True,
        validators=[code_validator],
        help_text="A short unique code, for example UP-KNP-01. Saved in capitals.",
    )
    # PROTECT: a state cannot be deleted while STPs still use it.
    state = models.ForeignKey(State, on_delete=models.PROTECT, related_name="stps")
    city = models.CharField(max_length=100)
    address = models.TextField(blank=True)
    capacity_mld = models.DecimalField(
        "capacity (MLD)",
        max_digits=8,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Million litres per day.",
    )
    phase = models.CharField(max_length=50, blank=True, help_text="For example: Phase 1.")
    category = models.CharField(max_length=10, choices=Category.choices)
    status = models.CharField(
        "operational status",
        max_length=15,
        choices=Status.choices,
        default=Status.OPERATIONAL,
    )
    installation_date = models.DateField(null=True, blank=True)
    operators = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="assigned_stps",
        help_text="Operators can only see the STPs they are assigned to.",
    )
    # Assigned on the Users page.
    customers = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="customer_stps"
    )
    technicians = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="technician_stps"
    )

    objects = STPQuerySet.as_manager()

    class Meta:
        verbose_name = "STP"
        verbose_name_plural = "STPs"
        ordering = ["name", "code"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(capacity_mld__gt=0), name="stp_capacity_above_zero"
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"

    def get_absolute_url(self):
        return reverse("stations:stp_detail", args=[self.pk])

    def clean(self):
        # Runs before the uniqueness check, so "up-01" and "UP-01" are the same.
        self.code = self.code.upper()

    def save(self, *args, **kwargs):
        self.code = self.code.upper()
        super().save(*args, **kwargs)


class SiteQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The same rule as for STPs."""
        return self.filter(user.stp_rule("stp__"))


class Site(TimeStampedModel):
    """A monitoring point: where water enters (inlet) or leaves (outlet) an STP."""

    class SiteType(models.TextChoices):
        INLET = "inlet", "Inlet"
        OUTLET = "outlet", "Outlet"

    class Interval(models.IntegerChoices):
        """How often a site should send a reading, in minutes."""

        MINUTES_15 = 15, "Every 15 minutes"
        MINUTES_30 = 30, "Every 30 minutes"
        HOUR = 60, "Every hour"
        HOURS_2 = 120, "Every 2 hours"
        HOURS_4 = 240, "Every 4 hours"
        HOURS_6 = 360, "Every 6 hours"
        HOURS_8 = 480, "Every 8 hours"
        HOURS_12 = 720, "Every 12 hours"
        DAY = 1440, "Once a day"
        WEEK = 10080, "Once a week"

    stp = models.ForeignKey(
        STP, verbose_name="STP", on_delete=models.CASCADE, related_name="sites"
    )
    name = models.CharField("site name", max_length=150)
    code = models.CharField(
        "site code",
        max_length=30,
        unique=True,
        validators=[code_validator],
        help_text="A short unique code, for example UP-KNP-01-IN. Saved in capitals.",
    )
    site_type = models.CharField(max_length=10, choices=SiteType.choices)
    is_active = models.BooleanField("monitoring active", default=True)
    installation_date = models.DateField(null=True, blank=True)
    # There is no default, because sites report at different frequencies.
    expected_interval = models.PositiveIntegerField(
        "expected reading interval",
        choices=Interval.choices,
        null=True,
        blank=True,
        help_text="Used to find missing data. Leave empty if there is no schedule.",
    )
    # Filled in automatically once readings arrive.
    last_data_received = models.DateTimeField(null=True, blank=True, editable=False)

    objects = SiteQuerySet.as_manager()

    class Meta:
        ordering = ["stp__name", "site_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["stp", "site_type"],
                name="one_site_of_each_type_per_stp",
                violation_error_message="This STP already has a site of this type.",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"

    def get_absolute_url(self):
        return reverse("stations:site_detail", args=[self.pk])

    def clean(self):
        self.code = self.code.upper()

    def save(self, *args, **kwargs):
        self.code = self.code.upper()
        super().save(*args, **kwargs)
