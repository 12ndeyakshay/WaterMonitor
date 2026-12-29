from django import forms

from analytics.forms import STPPeriodForm, WindowField
from readings.models import Parameter
from stations.models import Site


class ReportForm(STPPeriodForm):
    """The filters above a report. Filters the report cannot use are removed."""

    defaults = {"window": WindowField.DEFAULT}

    site = forms.ModelChoiceField(
        queryset=Site.objects.none(), required=False, empty_label="Any site"
    )
    parameter = forms.ModelChoiceField(
        queryset=Parameter.objects.none(), required=False, empty_label="All parameters"
    )
    window = WindowField()

    def __init__(self, data, *args, user, report_type, **kwargs):
        self.max_days = report_type.max_days
        super().__init__(data, *args, user=user, **kwargs)
        self.fields["site"].queryset = Site.objects.visible_to(user)
        self.fields["parameter"].queryset = Parameter.objects.filter(
            code__in=report_type.parameters
        )
        for name in ("site", "parameter", "window"):
            if name not in report_type.extra_filters:
                del self.fields[name]

    def clean(self):
        data = super().clean()
        site, stp = data.get("site"), data.get("stp")
        if site and stp and site.stp_id != stp.pk:
            self.add_error("site", "This site belongs to another STP.")
        return data

    def chosen_sites(self):
        sites = Site.objects.filter(stp__in=self.chosen_stps())
        if self.cleaned_data.get("site"):
            sites = sites.filter(pk=self.cleaned_data["site"].pk)
        return sites

    def applied_filters(self):
        """Return [(label, value)] for every filter in use, except the dates."""
        filters = []
        for name, field in self.fields.items():
            value = self.cleaned_data[name]
            if name in ("from_date", "to_date") or not value:
                continue
            if name == "window":
                value = dict(WindowField.CHOICES)[value]
            filters.append((field.label or name.capitalize(), str(value)))
        return filters
