from django import forms

from analytics.forms import STPPeriodForm
from stations.models import STP, Site


class DashboardForm(STPPeriodForm):
    """The filters above the dashboard. They apply to every card and chart."""

    site_type = forms.ChoiceField(
        choices=[("", "Any type"), *Site.SiteType.choices], required=False
    )
    category = forms.ChoiceField(
        choices=[("", "Any category"), *STP.Category.choices], required=False
    )
    min_capacity = forms.DecimalField(
        label="Min capacity (MLD)", min_value=0, required=False
    )
    max_capacity = forms.DecimalField(
        label="Max capacity (MLD)", min_value=0, required=False
    )

    def chosen_stps(self):
        stps = super().chosen_stps()
        chosen = self.cleaned_data
        if chosen["category"]:
            stps = stps.filter(category=chosen["category"])
        if chosen["min_capacity"] is not None:
            stps = stps.filter(capacity_mld__gte=chosen["min_capacity"])
        if chosen["max_capacity"] is not None:
            stps = stps.filter(capacity_mld__lte=chosen["max_capacity"])
        return stps
