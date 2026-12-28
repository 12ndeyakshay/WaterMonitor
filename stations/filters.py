"""Filter panels for the STP and site lists."""

import django_filters

from core.filters import search
from core.forms import FilterForm

from .models import STP, Site, State


class STPFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(label="Search name, code or city", method="filter_search")
    state = django_filters.ModelChoiceFilter(
        queryset=State.objects.all(), empty_label="Any state"
    )
    category = django_filters.ChoiceFilter(
        choices=STP.Category.choices, empty_label="Any category"
    )
    status = django_filters.ChoiceFilter(
        label="Status", choices=STP.Status.choices, empty_label="Any status"
    )
    min_capacity = django_filters.NumberFilter(
        label="Min capacity (MLD)", field_name="capacity_mld", lookup_expr="gte"
    )
    max_capacity = django_filters.NumberFilter(
        label="Max capacity (MLD)", field_name="capacity_mld", lookup_expr="lte"
    )

    class Meta:
        model = STP
        form = FilterForm
        fields = []

    def filter_search(self, queryset, name, value):
        return search(queryset, value, ["name", "code", "city"])


class SiteFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(label="Search site or STP", method="filter_search")
    state = django_filters.ModelChoiceFilter(
        label="State",
        field_name="stp__state",
        queryset=State.objects.all(),
        empty_label="Any state",
    )
    site_type = django_filters.ChoiceFilter(
        choices=Site.SiteType.choices, empty_label="Any type"
    )
    monitoring = django_filters.ChoiceFilter(
        label="Monitoring",
        method="filter_monitoring",
        choices=[("active", "Active"), ("inactive", "Inactive")],
        empty_label="Any status",
    )

    class Meta:
        model = Site
        form = FilterForm
        fields = []

    def filter_search(self, queryset, name, value):
        return search(queryset, value, ["name", "code", "stp__name", "stp__code"])

    def filter_monitoring(self, queryset, name, value):
        return queryset.filter(is_active=value == "active")
