from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Max
from django.urls import reverse
from django.utils import timezone

from core.models import TimeStampedModel
from stations.models import Site


class Parameter(models.Model):
    """
    Describes one measurement: its display name and unit.

    The measured numbers live in the Reading columns below. Each "code" here is
    the name of one of those columns. A migration fills this table.
    """

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=50)
    unit = models.CharField(max_length=20)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order"]

    def __str__(self):
        # pH has no separate unit, so avoid showing "pH (pH)".
        return self.name if self.unit == self.name else f"{self.name} ({self.unit})"


class ReadingQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The same rule as for STPs."""
        return self.filter(user.stp_rule("site__stp__"))


def measurement(label, max_digits=10, decimal_places=2, maximum=None):
    """
    Build one measurement column. Blank means "not measured", which is not 0.

    The limits only reject impossible numbers, such as a pH of 15. Limits for
    acceptable water quality are configurable and belong to the alerts module.
    """
    validators = [MinValueValidator(Decimal("0"))]
    if maximum is not None:
        validators.append(MaxValueValidator(Decimal(maximum)))
    return models.DecimalField(
        label,
        max_digits=max_digits,
        decimal_places=decimal_places,
        null=True,
        blank=True,
        validators=validators,
    )


class Reading(TimeStampedModel):
    """The values measured at one site at one moment."""

    # The measurement columns, in display order.
    PARAMETER_FIELDS = [
        "ph",
        "bod",
        "cod",
        "tss",
        "nh4n",
        "no3n",
        "temperature",
        "flow",
        "totalizer",
    ]

    # The STP is not stored again here: it is always "reading.site.stp".
    # PROTECT: a site cannot be deleted while it has readings.
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="readings")
    # Stored in UTC and shown in Indian Standard Time.
    reading_at = models.DateTimeField("reading date and time (IST)", db_index=True)

    ph = measurement("pH", max_digits=4, maximum="14")
    bod = measurement("BOD")
    cod = measurement("COD")
    tss = measurement("TSS")
    nh4n = measurement("NH4-N")
    no3n = measurement("NO3-N")
    temperature = measurement("temperature", max_digits=5, maximum="100")
    flow = measurement("flow", decimal_places=3)
    totalizer = measurement("totalizer", max_digits=16)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="added by",
        on_delete=models.SET_NULL,
        null=True,
        editable=False,
        related_name="readings",
    )

    objects = ReadingQuerySet.as_manager()

    class Meta:
        ordering = ["-reading_at", "site"]
        constraints = [
            models.UniqueConstraint(
                fields=["site", "reading_at"],
                name="one_reading_per_site_and_time",
                violation_error_message=(
                    "A reading for this site at this date and time already exists."
                ),
            )
        ]

    def __str__(self):
        local_time = timezone.localtime(self.reading_at)
        return f"{self.site.code} at {local_time:%d %b %Y, %H:%M}"

    def get_absolute_url(self):
        return reverse("readings:reading_detail", args=[self.pk])

    def drop_seconds(self):
        # Readings are kept to the minute, so 10:00:05 counts as 10:00 and
        # cannot slip past the duplicate check.
        if self.reading_at:
            self.reading_at = self.reading_at.replace(second=0, microsecond=0)

    def clean(self):
        self.drop_seconds()
        if self.reading_at and self.reading_at > timezone.now():
            raise ValidationError({"reading_at": "The reading time is in the future."})
        if self.reading_at and self.reading_at.year < 2000:
            raise ValidationError({"reading_at": "The year must be 2000 or later."})
        if all(getattr(self, name) is None for name in self.PARAMETER_FIELDS):
            raise ValidationError("Enter a value for at least one parameter.")

    def save(self, *args, **kwargs):
        self.drop_seconds()
        # An edit may move the reading to another site, so refresh both.
        old_site_ids = Reading.objects.filter(pk=self.pk).values_list("site_id", flat=True)
        site_ids = {self.site_id, *old_site_ids}
        super().save(*args, **kwargs)
        update_last_data_received(site_ids)

    def delete(self, *args, **kwargs):
        site_id = self.site_id
        result = super().delete(*args, **kwargs)
        update_last_data_received([site_id])
        return result


def update_last_data_received(site_ids):
    """Set each site's "last data received" to the time of its newest reading."""
    for site_id in site_ids:
        newest = Reading.objects.filter(site_id=site_id).aggregate(Max("reading_at"))
        Site.objects.filter(pk=site_id).update(
            last_data_received=newest["reading_at__max"]
        )


class RefusedDuplicate(models.Model):
    """
    A reading that was sent again, although its site already had one for that time.

    The second reading is not saved. This only remembers that it happened, because
    many repeats can mean that a device or a person sends the same data twice.
    """

    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, related_name="refused_duplicates"
    )
    reading_at = models.DateTimeField("reading date and time (IST)", db_index=True)
    created_at = models.DateTimeField("refused at", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        local_time = timezone.localtime(self.reading_at)
        return f"Repeat of {self.site.code} at {local_time:%d %b %Y, %H:%M}"


class UploadHistoryQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Super Admins see every upload; operators see their own."""
        if user.is_super_admin:
            return self
        return self.filter(uploaded_by=user)


class UploadHistory(models.Model):
    """The result of one uploaded file. The file itself is not kept."""

    class Status(models.TextChoices):
        IMPORTED = "imported", "Imported"
        REJECTED = "rejected", "Rejected"

    file_name = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=Status.choices)
    total_rows = models.PositiveIntegerField()
    imported_rows = models.PositiveIntegerField(default=0)
    failed_rows = models.PositiveIntegerField(default=0)
    # [{"row": 5, "column": "ph", "value": "15", "message": "..."}]
    errors = models.JSONField(default=list)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="uploads",
    )
    created_at = models.DateTimeField("uploaded at", auto_now_add=True, db_index=True)

    objects = UploadHistoryQuerySet.as_manager()

    class Meta:
        verbose_name = "upload"
        verbose_name_plural = "uploads"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.file_name

    def get_absolute_url(self):
        return reverse("readings:upload_detail", args=[self.pk])
