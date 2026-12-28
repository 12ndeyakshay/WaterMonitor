import django_filters

from core.filters import search
from core.forms import FilterForm
from stations.models import STP, Site

from .models import Parameter, Reading


# The drop-downs only offer STPs and sites the logged-in user may see.
def visible_stps(request):
    return STP.objects.visible_to(request.user)


def visible_sites(request):
    return Site.objects.visible_to(request.user)


class ReadingFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(label="Search STP or site", method="filter_search")
    stp = django_filters.ModelChoiceFilter(
        label="STP", field_name="site__stp", queryset=visible_stps, empty_label="Any STP"
    )
    site = django_filters.ModelChoiceFilter(
        queryset=visible_sites, empty_label="Any site"
    )
    site_type = django_filters.ChoiceFilter(
        label="Site type",
        field_name="site__site_type",
        choices=Site.SiteType.choices,
        empty_label="Any type",
    )
    from_date = django_filters.DateFilter(
        label="From date", field_name="reading_at", lookup_expr="date__gte"
    )
    to_date = django_filters.DateFilter(
        label="To date", field_name="reading_at", lookup_expr="date__lte"
    )
    parameter = django_filters.ModelChoiceFilter(
        label="Parameter",
        method="filter_parameter",
        queryset=Parameter.objects.all(),
        to_field_name="code",
        empty_label="All parameters",
    )

    class Meta:
        model = Reading
        form = FilterForm
        fields = []

    def filter_search(self, queryset, name, value):
        return search(
            queryset,
            value,
            ["site__name", "site__code", "site__stp__name", "site__stp__code"],
        )

    def filter_parameter(self, queryset, name, parameter):
        """Keep readings in which this parameter was measured."""
        return queryset.filter(**{f"{parameter.code}__isnull": False})
