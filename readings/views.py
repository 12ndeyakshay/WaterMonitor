from io import BytesIO

from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, FormView, ListView, UpdateView
from django_filters.views import FilterView
from openpyxl import Workbook

from accounts.models import User
from accounts.permissions import RoleRequiredMixin, SuperAdminRequiredMixin
from core.audit import AuditedFormMixin, record
from core.exports import csv_response, safe_cell
from core.models import AuditLog
from stations.models import Site

from .filters import ReadingFilter
from .forms import ReadingForm, UploadForm
from .importer import ALL_COLUMNS, FileError, import_file
from .models import Parameter, Reading, RefusedDuplicate, UploadHistory

# Everyone can look, operators and customers only at their own STPs. Super Admins and
# operators can add and edit. Only Super Admins can delete.


READING_INTRO = (
    "Leave a value blank if it was not measured. Enter 0 only for a real zero."
)


class VisibleReadingsMixin:
    """Limit any reading page to the readings this user may see."""

    def get_queryset(self):
        return Reading.objects.visible_to(self.request.user).select_related(
            "site__stp", "created_by"
        )


class ReadingListView(VisibleReadingsMixin, FilterView):
    filterset_class = ReadingFilter
    template_name = "readings/reading_list.html"
    context_object_name = "readings"
    paginate_by = 25

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Choosing one parameter in the filter shows only that column.
        form = context["filter"].form
        chosen = form.cleaned_data.get("parameter") if form.is_valid() else None
        parameters = [chosen] if chosen else list(Parameter.objects.all())
        for reading in context["readings"]:
            reading.shown_values = [getattr(reading, p.code) for p in parameters]
        context["parameters"] = parameters
        return context


class ReadingDetailView(VisibleReadingsMixin, DetailView):
    template_name = "readings/reading_detail.html"
    context_object_name = "reading"

    def get_context_data(self, **kwargs):
        measurements = [
            (parameter, getattr(self.object, parameter.code))
            for parameter in Parameter.objects.all()
        ]
        return super().get_context_data(
            measurements=measurements,
            alerts=self.object.alerts.select_related("parameter"),
            **kwargs,
        )


class ReadingEntryRequiredMixin(RoleRequiredMixin):
    """For pages that add or change readings. Viewers are kept out."""

    allowed_roles = (User.Role.SUPER_ADMIN, User.Role.OPERATOR)


class ReadingFormMixin(ReadingEntryRequiredMixin, AuditedFormMixin, SuccessMessageMixin):
    """Everything the add and edit pages have in common."""

    form_class = ReadingForm
    template_name = "form_page.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}


class ReadingCreateView(ReadingFormMixin, CreateView):
    model = Reading
    success_message = "The reading was added."
    extra_context = {
        "page_title": "Add reading",
        "submit_label": "Add reading",
        "intro": READING_INTRO,
        "cancel_url": reverse_lazy("readings:reading_list"),
    }

    def get_initial(self):
        return {"site": self.request.GET.get("site")}  # From a site's page.

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        return super().form_valid(form)

    def form_invalid(self, form):
        # The form already shows the error. Here the repeat is only counted.
        sent = form.instance
        if Reading.objects.filter(site=sent.site_id, reading_at=sent.reading_at).exists():
            RefusedDuplicate.objects.create(site=sent.site, reading_at=sent.reading_at)
        return super().form_invalid(form)


class ReadingUpdateView(ReadingFormMixin, VisibleReadingsMixin, UpdateView):
    success_message = "The reading was updated."
    extra_context = {
        "page_title": "Edit reading",
        "submit_label": "Save changes",
        "intro": READING_INTRO,
    }

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            cancel_url=self.object.get_absolute_url(), **kwargs
        )


class ReadingDeleteView(SuperAdminRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        reading = get_object_or_404(Reading, pk=pk)
        # Keep the deleted values in the audit log.
        values = {
            str(parameter): [str(getattr(reading, parameter.code)), ""]
            for parameter in Parameter.objects.all()
            if getattr(reading, parameter.code) is not None
        }
        with transaction.atomic():
            record(request.user, AuditLog.Action.DELETE, reading, values)
            reading.delete()
        messages.success(request, "The reading was deleted.")
        return redirect("readings:reading_list")


# --- CSV and Excel upload ----------------------------------------------------


class VisibleUploadsMixin(ReadingEntryRequiredMixin):
    """Operators see their own uploads. Super Admins see all of them."""

    def get_queryset(self):
        return UploadHistory.objects.visible_to(self.request.user).select_related(
            "uploaded_by"
        )


class UploadListView(VisibleUploadsMixin, ListView):
    template_name = "readings/upload_list.html"
    context_object_name = "uploads"
    paginate_by = 20


class UploadDetailView(VisibleUploadsMixin, DetailView):
    template_name = "readings/upload_detail.html"
    context_object_name = "upload"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            first_errors=self.object.errors[:20], **kwargs
        )


class UploadCreateView(ReadingEntryRequiredMixin, FormView):
    form_class = UploadForm
    template_name = "readings/upload_form.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(parameters=Parameter.objects.all(), **kwargs)

    def form_valid(self, form):
        try:
            upload = import_file(form.cleaned_data["file"], self.request.user)
        except FileError as error:
            form.add_error("file", str(error))
            return self.form_invalid(form)
        alerts_opened = getattr(upload, "alerts_opened", 0)
        if alerts_opened:
            messages.warning(
                self.request, f"Values outside the limits opened new alerts: {alerts_opened}."
            )
        return redirect(upload)


class UploadErrorsView(VisibleUploadsMixin, DetailView):
    """Download every problem found in a rejected file."""

    def render_to_response(self, context):
        return csv_response(
            f"upload-{self.object.pk}-errors.csv",
            ["Row", "Column", "Value", "Problem"],
            [
                [error["row"], error["column"], error["value"], error["message"]]
                for error in self.object.errors
            ],
        )


class UploadTemplateView(ReadingEntryRequiredMixin, View):
    """
    Download an empty file with the right headers.

    It has no example row, so nobody can import made-up numbers by accident.
    """

    def get(self, request, file_type):
        if file_type == "csv":
            return csv_response("readings-template.csv", ALL_COLUMNS, [])
        if file_type == "xlsx":
            return self.excel_template()
        raise Http404

    def excel_template(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Readings"
        sheet.append(ALL_COLUMNS)

        # A second sheet lists the codes this user can use. The import only
        # reads the first sheet.
        codes = workbook.create_sheet("Site codes")
        codes.append(["site_code", "STP", "Type"])
        sites = Site.objects.visible_to(self.request.user).filter(is_active=True)
        for site in sites.select_related("stp"):
            codes.append(
                [site.code, safe_cell(site.stp.name), site.get_site_type_display()]
            )
        for page in workbook:
            for cell in page[1]:
                page.column_dimensions[cell.column_letter].width = 16

        output = BytesIO()
        workbook.save(output)
        response = HttpResponse(
            output.getvalue(),
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        )
        response["Content-Disposition"] = 'attachment; filename="readings-template.xlsx"'
        return response
