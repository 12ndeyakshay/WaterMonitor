from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import TimeStampedModel
from readings.models import Parameter
from stations.models import Site


class SensorRule(TimeStampedModel):
    """
    When do the values of one parameter look suspicious?

    There is one rule for each parameter. A migration fills in starting values,
    which Super Admins can change. An empty box switches that check off.
    """

    parameter = models.OneToOneField(
        Parameter, on_delete=models.CASCADE, related_name="sensor_rule"
    )
    stuck_hours = models.PositiveSmallIntegerField(
        "same value for (hours)",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(168)],
        help_text="Suspicious when the value does not change for this long.",
    )
    zero_is_normal = models.BooleanField(
        "zero may repeat",
        default=False,
        help_text="For example, flow stays at zero while a plant is stopped.",
    )
    jump_percent = models.PositiveSmallIntegerField(
        "sudden change (%)",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10000)],
        help_text=(
            "Suspicious when a value differs by more than this from the middle "
            "value of the readings before it."
        ),
    )
    expected_interval = models.PositiveIntegerField(
        "expected reading interval",
        choices=Site.Interval.choices,
        null=True,
        blank=True,
        help_text=(
            "Only if this parameter is measured less often than the others, such "
            "as a daily laboratory test. Empty means the interval of each site."
        ),
    )

    class Meta:
        ordering = ["parameter__sort_order"]

    def __str__(self):
        return f"Sensor checks for {self.parameter.name}"
