from datetime import date, datetime, time, timedelta

from django import forms
from django.utils import timezone

from core.forms import BootstrapFormMixin
from stations.models import STP, State

from .efficiency import EFFICIENCY_PARAMETERS

FIRST_DATE = date(2000, 1, 1)  # Readings cannot be older than this either.


class PeriodForm(BootstrapFormMixin, forms.Form):
    """
    Choose a period. Empty boxes get a default, so a page opened without any
    choices shows the last "default_days" days.
    """

    default_days = 30
    max_days = 366
    defaults = {}

    from_date = forms.DateField(widget=forms.DateInput())
    to_date = forms.DateField(widget=forms.DateInput())

    def __init__(self, data, *args, **kwargs):
        today = timezone.localdate()
        defaults = {
            "from_date": today - timedelta(days=self.default_days - 1),
            "to_date": today,
            **self.defaults,
        }
        data = data.copy()
        for name, value in defaults.items():
            if not data.get(name):
                data[name] = str(value)
        super().__init__(data, *args, **kwargs)

    def clean_from_date(self):
        from_date = self.cleaned_data["from_date"]
        if from_date < FIRST_DATE:
            raise forms.ValidationError("The year must be 2000 or later.")
        return from_date

    def clean_to_date(self):
        to_date = self.cleaned_data["to_date"]
        if to_date > timezone.localdate():
            raise forms.ValidationError("This date is in the future.")
        return to_date

    def clean(self):
        data = super().clean()
        first, last = data.get("from_date"), data.get("to_date")
        if first and last:
            if first > last:
                self.add_error("from_date", "This must not be after the end date.")
            elif (last - first).days >= self.max_days:
                self.add_error("from_date", f"Choose at most {self.max_days} days.")
        return data

    @property
    def start(self):
        """Midnight at the start of the first day, in Indian time."""
        return timezone.make_aware(
            datetime.combine(self.cleaned_data["from_date"], time.min)
        )

    @property
    def end(self):
        """Midnight at the end of the last day, in Indian time."""
        next_day = self.cleaned_data["to_date"] + timedelta(days=1)
        return timezone.make_aware(datetime.combine(next_day, time.min))


class STPPeriodForm(PeriodForm):
    """A period, and optionally one state or one STP."""

    state = forms.ModelChoiceField(
        queryset=State.objects.all(), required=False, empty_label="Any state"
    )
    stp = forms.ModelChoiceField(
        label="STP", queryset=STP.objects.none(), required=False, empty_label="Any STP"
    )

    def __init__(self, data, *args, user, **kwargs):
        super().__init__(data, *args, **kwargs)
        self.visible_stps = STP.objects.visible_to(user)
        self.fields["stp"].queryset = self.visible_stps

    def chosen_stps(self):
        stps = self.visible_stps.select_related("state")
        if self.cleaned_data["state"]:
            stps = stps.filter(state=self.cleaned_data["state"])
        if self.cleaned_data["stp"]:
            stps = stps.filter(pk=self.cleaned_data["stp"].pk)
        return stps


class WindowField(forms.TypedChoiceField):
    """How far apart, in minutes, matched readings may be."""

    CHOICES = [
        (15, "15 minutes"),
        (30, "30 minutes"),
        (60, "1 hour"),
        (120, "2 hours"),
        (360, "6 hours"),
        (720, "12 hours"),
    ]
    DEFAULT = 60

    def __init__(self):
        super().__init__(label="Matching window", choices=self.CHOICES, coerce=int)


class EfficiencyForm(STPPeriodForm):
    defaults = {"window": WindowField.DEFAULT}
    window = WindowField()


class EfficiencyDetailForm(PeriodForm):
    defaults = {"window": WindowField.DEFAULT, "parameter": EFFICIENCY_PARAMETERS[0]}
    parameter = forms.ChoiceField(
        choices=[(code, code.upper()) for code in EFFICIENCY_PARAMETERS]
    )
    window = WindowField()


class AvailabilityForm(STPPeriodForm):
    default_days = 7
