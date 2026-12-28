import django_filters

from core.filters import search
from core.forms import FilterForm
from readings.filters import visible_stps
from readings.models import Parameter
from stations.models import Site

from .models import Alert


class AlertFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(label="Search STP or site", method="filter_search")
    status = django_filters.ChoiceFilter(
        choices=Alert.Status.choices, empty_label="Any status"
    )
    stp = django_filters.ModelChoiceFilter(
        label="STP",
        field_name="reading__site__stp",
        queryset=visible_stps,
        empty_label="Any STP",
    )
    site_type = django_filters.ChoiceFilter(
        label="Site type",
        field_name="reading__site__site_type",
        choices=Site.SiteType.choices,
        empty_label="Any type",
    )
    parameter = django_filters.ModelChoiceFilter(
        queryset=Parameter.objects.all(), empty_label="Any parameter"
    )
    from_date = django_filters.DateFilter(
        label="From date", field_name="reading__reading_at", lookup_expr="date__gte"
    )
    to_date = django_filters.DateFilter(
        label="To date", field_name="reading__reading_at", lookup_expr="date__lte"
    )

    class Meta:
        model = Alert
        form = FilterForm
        fields = []

    def filter_search(self, queryset, name, value):
        site = "reading__site"
        return search(
            queryset,
            value,
            [f"{site}__name", f"{site}__code", f"{site}__stp__name", f"{site}__stp__code"],
        )
