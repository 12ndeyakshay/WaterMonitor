import django_filters

from accounts.models import User
from core.filters import search
from core.forms import FilterForm
from readings.filters import visible_stps

from .models import Ticket


def technicians(request):
    """Only technicians who share a plant with the logged-in user."""
    return User.objects.filter(
        role=User.Role.TECHNICIAN, technician_stps__in=visible_stps(request)
    ).distinct()


class TicketFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(label="Search STP or site", method="filter_search")
    status = django_filters.ChoiceFilter(
        choices=[("unresolved", "Not resolved"), *Ticket.Status.choices],
        empty_label="Any status",
        method="filter_status",
    )
    problem = django_filters.ChoiceFilter(
        choices=Ticket.Problem.choices, empty_label="Any problem"
    )
    stp = django_filters.ModelChoiceFilter(
        label="STP", field_name="site__stp", queryset=visible_stps, empty_label="Any STP"
    )
    technician = django_filters.ModelChoiceFilter(
        queryset=technicians,
        empty_label="Anybody",
        null_label="Nobody yet",
    )

    class Meta:
        model = Ticket
        form = FilterForm
        fields = []

    def filter_search(self, queryset, name, value):
        fields = ["site__name", "site__code", "site__stp__name", "site__stp__code"]
        return search(queryset, value, fields)

    def filter_status(self, queryset, name, value):
        if value == "unresolved":
            return queryset.unresolved()
        return queryset.filter(status=value)
