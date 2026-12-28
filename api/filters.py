"""The website's filters, plus what only the API needs."""

import django_filters
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field

from alerts.filters import AlertFilter
from readings.filters import ReadingFilter, visible_stps
from readings.models import Parameter
from stations.filters import SiteFilter


class SiteAPIFilter(SiteFilter):
    stp = django_filters.ModelChoiceFilter(label="STP", queryset=visible_stps)


class ReadingAPIFilter(ReadingFilter):
    @extend_schema_field(OpenApiTypes.STR)  # For the documentation page
    def filter_parameter(self, queryset, name, parameter):
        return super().filter_parameter(queryset, name, parameter)


class AlertAPIFilter(AlertFilter):
    # Programs use the code, such as "bod", instead of an internal number.
    parameter = django_filters.ModelChoiceFilter(
        label="Parameter code", queryset=Parameter.objects.all(), to_field_name="code"
    )
