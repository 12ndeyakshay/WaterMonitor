import django_filters
from django.db.models import Q

from .forms import FilterForm
from .models import AuditLog


def search(queryset, text, fields):
    """Keep rows where every word of the text appears in at least one field."""
    for word in text.split():
        matches = Q()
        for field in fields:
            matches |= Q(**{f"{field}__icontains": word})
        queryset = queryset.filter(matches)
    return queryset


class AuditLogFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(label="Search record or user", method="filter_search")
    action = django_filters.ChoiceFilter(
        choices=AuditLog.Action.choices, empty_label="Any action"
    )
    from_date = django_filters.DateFilter(
        label="From date", field_name="created_at", lookup_expr="date__gte"
    )
    to_date = django_filters.DateFilter(
        label="To date", field_name="created_at", lookup_expr="date__lte"
    )

    class Meta:
        model = AuditLog
        form = FilterForm
        fields = []

    def filter_search(self, queryset, name, value):
        return search(
            queryset, value, ["object_label", "object_type", "user__username"]
        )
