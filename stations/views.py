from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, UpdateView
from django_filters.views import FilterView

from accounts.permissions import SuperAdminRequiredMixin
from core.audit import AuditedFormMixin, record
from core.models import AuditLog

from .filters import SiteFilter, STPFilter
from .forms import SiteForm, STPForm
from .models import STP, Site

# Everyone can look (operators and customers only at their own STPs, through "visible_to").
# Only Super Admins can add, change or delete.


# --- STPs --------------------------------------------------------------------


class STPListView(FilterView):
    filterset_class = STPFilter
    template_name = "stations/stp_list.html"
    context_object_name = "stps"
    paginate_by = 20

    def get_queryset(self):
        # select_related and prefetch_related load the states and sites up
        # front, instead of running extra queries for every row.
        return (
            STP.objects.visible_to(self.request.user)
            .select_related("state")
            .prefetch_related("sites")
        )


class STPDetailView(DetailView):
    template_name = "stations/stp_detail.html"
    context_object_name = "stp"

    def get_queryset(self):
        return STP.objects.visible_to(self.request.user).select_related("state")

    def get_context_data(self, **kwargs):
        sites = list(self.object.sites.all())
        used_types = {site.site_type for site in sites}
        missing_types = [
            choice for choice in Site.SiteType.choices if choice[0] not in used_types
        ]
        return super().get_context_data(
            sites=sites, missing_types=missing_types, **kwargs
        )


class STPCreateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, CreateView
):
    model = STP
    form_class = STPForm
    template_name = "form_page.html"
    success_message = "STP %(name)s was added."
    extra_context = {
        "page_title": "Add STP",
        "submit_label": "Add STP",
        "cancel_url": reverse_lazy("stations:stp_list"),
    }


class STPUpdateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, UpdateView
):
    model = STP
    form_class = STPForm
    template_name = "form_page.html"
    success_message = "STP %(name)s was updated."
    extra_context = {"page_title": "Edit STP", "submit_label": "Save changes"}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            cancel_url=self.object.get_absolute_url(), **kwargs
        )


class STPDeleteView(SuperAdminRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        stp = get_object_or_404(STP, pk=pk)
        try:
            with transaction.atomic():
                # Logged first, because deleting clears the record's ID.
                sites = ", ".join(str(site) for site in stp.sites.all())
                record(
                    request.user,
                    AuditLog.Action.DELETE,
                    stp,
                    {"Sites": [sites, ""]} if sites else None,
                )
                stp.delete()
        except ProtectedError:
            # The database refused, and "atomic" also undid the log line.
            messages.error(
                request,
                f"{stp.name} has water quality readings, so it cannot be deleted. "
                'Set its status to "Not operational" instead.',
            )
            return redirect(stp)
        messages.success(request, f"STP {stp.name} was deleted.")
        return redirect("stations:stp_list")


# --- Monitoring sites --------------------------------------------------------


class SiteListView(FilterView):
    filterset_class = SiteFilter
    template_name = "stations/site_list.html"
    context_object_name = "sites"
    paginate_by = 20

    def get_queryset(self):
        return Site.objects.visible_to(self.request.user).select_related("stp__state")


class SiteDetailView(DetailView):
    template_name = "stations/site_detail.html"
    context_object_name = "site"

    def get_queryset(self):
        return Site.objects.visible_to(self.request.user).select_related("stp__state")


class SiteCreateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, CreateView
):
    model = Site
    form_class = SiteForm
    template_name = "form_page.html"
    success_message = "Site %(name)s was added."
    extra_context = {
        "page_title": "Add monitoring site",
        "submit_label": "Add site",
        "cancel_url": reverse_lazy("stations:site_list"),
    }

    def get_initial(self):
        # The STP page links here with ?stp=5&site_type=inlet.
        return {
            "stp": self.request.GET.get("stp"),
            "site_type": self.request.GET.get("site_type"),
        }


class SiteUpdateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, UpdateView
):
    model = Site
    form_class = SiteForm
    template_name = "form_page.html"
    success_message = "Site %(name)s was updated."
    extra_context = {"page_title": "Edit monitoring site", "submit_label": "Save changes"}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            cancel_url=self.object.get_absolute_url(), **kwargs
        )


class SiteToggleActiveView(SuperAdminRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        site = get_object_or_404(Site, pk=pk)
        old, new = ("Yes", "No") if site.is_active else ("No", "Yes")
        with transaction.atomic():
            site.is_active = not site.is_active
            site.save()
            record(
                request.user,
                AuditLog.Action.UPDATE,
                site,
                {"Monitoring active": [old, new]},
            )
        state = "activated" if site.is_active else "deactivated"
        messages.success(request, f"Site {site.name} was {state}.")
        return redirect(site)
