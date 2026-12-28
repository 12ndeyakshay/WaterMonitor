from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, FormView, ListView, UpdateView
from django_filters.views import FilterView

from accounts.permissions import SuperAdminRequiredMixin
from core.audit import AuditedFormMixin, record
from core.models import AuditLog

from .filters import AlertFilter
from .forms import AlertStatusForm, ThresholdForm
from .models import Alert, ParameterThreshold
from .services import check_all_readings

# --- Alerts ------------------------------------------------------------------


class AlertListView(FilterView):
    filterset_class = AlertFilter
    template_name = "alerts/alert_list.html"
    context_object_name = "alerts"
    paginate_by = 25

    def get_queryset(self):
        return Alert.objects.visible_to(self.request.user).select_related(
            "parameter", "reading__site__stp"
        )


class AlertDetailView(FormView):
    """
    Shows an alert and its history, with a form to change its status.

    Everyone may look. Super Admins and assigned operators may use the form.
    """

    form_class = AlertStatusForm
    template_name = "alerts/alert_detail.html"

    def get_alert(self):
        alerts = Alert.objects.visible_to(self.request.user).select_related(
            "parameter", "reading__site__stp"
        )
        return get_object_or_404(alerts, pk=self.kwargs["pk"])

    def get(self, request, *args, **kwargs):
        self.alert = self.get_alert()
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if not request.user.can_enter_readings:
            raise PermissionDenied
        self.alert = self.get_alert()
        if not self.alert.next_statuses:
            # For example, a colleague resolved it while this page was open.
            messages.error(request, "This alert is already resolved.")
            return redirect(self.alert)
        return super().post(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "alert": self.alert}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            alert=self.alert,
            events=self.alert.events.select_related("user"),
            can_update=self.request.user.can_enter_readings and self.alert.next_statuses,
            **kwargs,
        )

    def form_valid(self, form):
        with transaction.atomic():
            self.alert.change_status(
                form.cleaned_data["status"], self.request.user, form.cleaned_data["note"]
            )
        messages.success(
            self.request, f"The alert is now {self.alert.get_status_display().lower()}."
        )
        return redirect(self.alert)


# --- Limits ------------------------------------------------------------------


class ThresholdListView(ListView):
    """Everyone may see the limits. Only Super Admins may change them."""

    queryset = ParameterThreshold.objects.select_related("parameter", "stp")
    template_name = "alerts/threshold_list.html"
    context_object_name = "thresholds"

    def get_queryset(self):
        limits = super().get_queryset()
        user = self.request.user
        if user.sees_assigned_stps_only:
            # General limits, plus those of the user's own STPs.
            limits = limits.filter(stp__isnull=True) | limits.filter(user.stp_rule("stp__"))
        return limits


class ThresholdFormMixin(SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin):
    model = ParameterThreshold
    form_class = ThresholdForm
    template_name = "form_page.html"
    success_url = reverse_lazy("alerts:threshold_list")


class ThresholdCreateView(ThresholdFormMixin, CreateView):
    success_message = "The limit was added. New readings are checked against it."
    extra_context = {
        "page_title": "Add limit",
        "submit_label": "Add limit",
        "cancel_url": reverse_lazy("alerts:threshold_list"),
    }


class ThresholdUpdateView(ThresholdFormMixin, UpdateView):
    success_message = "The limit was updated. Existing alerts were not changed."
    extra_context = {
        "page_title": "Edit limit",
        "submit_label": "Save changes",
        "cancel_url": reverse_lazy("alerts:threshold_list"),
    }


class ThresholdDeleteView(SuperAdminRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        limit = get_object_or_404(ParameterThreshold, pk=pk)
        with transaction.atomic():
            record(
                request.user,
                AuditLog.Action.DELETE,
                limit,
                {"Allowed range": [limit.allowed_range, ""]},
            )
            limit.delete()
        messages.success(request, "The limit was deleted. Existing alerts were kept.")
        return redirect("alerts:threshold_list")


class CheckReadingsView(SuperAdminRequiredMixin, View):
    """Check readings that were saved before the limits were entered."""

    http_method_names = ["post"]

    def post(self, request):
        count = check_all_readings()
        messages.success(
            request, f"All saved readings were checked. New alerts opened: {count}."
        )
        return redirect("alerts:threshold_list")
