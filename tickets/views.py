from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Case, Count, F, IntegerField, Max, Q, Value, When
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, FormView, ListView
from django_filters.views import FilterView

from accounts.models import User
from accounts.permissions import RoleRequiredMixin, SuperAdminRequiredMixin

from .filters import TicketFilter
from .forms import TicketCreateForm, TicketUpdateForm
from .models import Ticket
from .services import open_tickets

RECENT_DAYS = 30


class StaffRequiredMixin(RoleRequiredMixin):
    """Everyone except customers: tickets hold internal notes and names."""

    allowed_roles = (
        User.Role.SUPER_ADMIN,
        User.Role.OPERATOR,
        User.Role.TECHNICIAN,
        User.Role.VIEWER,
    )


class TicketListView(StaffRequiredMixin, FilterView):
    filterset_class = TicketFilter
    template_name = "tickets/ticket_list.html"
    context_object_name = "tickets"
    paginate_by = 25

    def get_queryset(self):
        # Unresolved tickets first, then the newest.
        resolved_last = Case(
            When(status=Ticket.Status.RESOLVED, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
        return (
            Ticket.objects.visible_to(self.request.user)
            .select_related("site__stp", "parameter", "technician")
            .order_by(resolved_last, "-created_at", "-pk")
        )


class TicketDetailView(StaffRequiredMixin, FormView):
    """
    Shows a ticket and its history, with a form to work on it.

    Super Admins and operators can do everything. The technician of the ticket
    can change its status and add notes. Others can only look.
    """

    form_class = TicketUpdateForm
    template_name = "tickets/ticket_detail.html"

    def get_ticket(self):
        pk = self.kwargs["pk"]
        if self.request.method == "POST":
            # Two people saving at once: the second one waits here for the first.
            Ticket.objects.select_for_update().filter(pk=pk).first()
        return get_object_or_404(Ticket.objects.visible_to(self.request.user), pk=pk)

    def may_update(self):
        user = self.request.user
        return self.ticket.can_be_managed_by(user) or self.ticket.can_be_worked_on_by(user)

    def get(self, request, *args, **kwargs):
        self.ticket = self.get_ticket()
        return super().get(request, *args, **kwargs)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.ticket = self.get_ticket()
        if not self.may_update():
            raise PermissionDenied
        return super().post(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        del kwargs["initial"]  # The form reads it from the ticket.
        return {**kwargs, "ticket": self.ticket, "user": self.request.user}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            ticket=self.ticket,
            events=self.ticket.events.select_related("user"),
            can_update=self.may_update(),
            **kwargs,
        )

    def form_valid(self, form):
        form.save(self.request.user)
        messages.success(self.request, "The ticket was updated.")
        return redirect(self.ticket)


class TicketCreateView(RoleRequiredMixin, CreateView):
    allowed_roles = (User.Role.SUPER_ADMIN, User.Role.OPERATOR)
    model = Ticket
    form_class = TicketCreateForm
    template_name = "form_page.html"
    extra_context = {
        "page_title": "New ticket",
        "submit_label": "Open ticket",
        "cancel_url": reverse_lazy("tickets:ticket_list"),
    }

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def get_initial(self):
        # The sensor page links here with its site and parameter filled in.
        return {name: self.request.GET.get(name) for name in ["site", "parameter"]}

    def form_valid(self, form):
        with transaction.atomic():
            response = super().form_valid(form)
            self.object.events.create(user=self.request.user, action="Opened")
        messages.success(self.request, "The ticket was opened. Now assign a technician.")
        return response


class CheckNowView(SuperAdminRequiredMixin, View):
    """Run the automatic check without waiting for its next turn."""

    http_method_names = ["post"]

    def post(self, request):
        count = len(open_tickets())
        messages.success(request, f"All sensors were checked. New tickets: {count}.")
        return redirect("tickets:ticket_list")


class TechnicianListView(SuperAdminRequiredMixin, ListView):
    """What every technician is working on and has finished."""

    template_name = "tickets/technician_list.html"
    context_object_name = "technicians"
    extra_context = {"recent_days": RECENT_DAYS}

    def get_queryset(self):
        since = timezone.now() - timedelta(days=RECENT_DAYS)
        recent = Q(tickets__status=Ticket.Status.RESOLVED, tickets__resolved_at__gte=since)
        people = User.objects.filter(role=User.Role.TECHNICIAN).annotate(
            open_count=Count("tickets", filter=Q(tickets__status=Ticket.Status.OPEN)),
            working_count=Count(
                "tickets", filter=Q(tickets__status=Ticket.Status.IN_PROGRESS)
            ),
            resolved_count=Count("tickets", filter=recent),
            average_time=Avg(
                F("tickets__resolved_at") - F("tickets__created_at"), filter=recent
            ),
        )
        # Asked separately: joining two lists in one query would count rows twice.
        last_seen = dict(
            User.objects.filter(role=User.Role.TECHNICIAN).values_list(
                "pk", Max("ticket_events__created_at")
            )
        )
        people = list(people.order_by("-is_active", "username"))
        for person in people:
            person.last_activity = last_seen[person.pk]
            person.average_hours = (
                person.average_time / timedelta(hours=1) if person.average_time else None
            )
        return people
