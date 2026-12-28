from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import TemplateView, View

from .builders import MAX_ROWS, REPORT_TYPES, ReportTooLarge
from .exporters import EXPORTERS, MAX_PDF_ROWS, as_text, report_details
from .forms import ReportForm

# Every role may view and export reports. Operators only get their assigned STPs.

TOO_LARGE = f"This report has more than {MAX_ROWS:,} rows. Choose fewer days or one STP."


def get_report_type(slug):
    if slug not in REPORT_TYPES:
        raise Http404
    return REPORT_TYPES[slug]


class ReportListView(TemplateView):
    template_name = "reports/report_list.html"
    extra_context = {"report_types": REPORT_TYPES.values()}


class ReportView(TemplateView):
    """Any of the eight reports as a web page."""

    template_name = "reports/report.html"
    rows_per_page = 50

    def get_context_data(self, **kwargs):
        report_type = get_report_type(self.kwargs["slug"])
        form = ReportForm(self.request.GET, user=self.request.user, report_type=report_type)
        context = super().get_context_data(form=form, report_type=report_type, **kwargs)
        if not form.is_valid():
            return context
        try:
            report = report_type.build(form)
        except ReportTooLarge:
            context["error"] = TOO_LARGE
            return context

        paginator = Paginator(report.rows, self.rows_per_page)
        page = paginator.get_page(self.request.GET.get("page"))
        context.update(
            report=report,
            details=report_details(report_type, form),
            summary=[(label, as_text(value)) for label, value in report.summary],
            table=[
                [
                    {"text": as_text(value), "numeric": column.numeric}
                    for value, column in zip(row, report.columns)
                ]
                for row in page
            ],
            paginator=paginator,
            page_obj=page,
            is_paginated=page.has_other_pages(),
            row_count=paginator.count,
            max_pdf_rows=MAX_PDF_ROWS,
            export_query=form.data.urlencode(),
        )
        return context


class ReportExportView(View):
    """Download a report with the same filters as the page."""

    def get(self, request, slug, file_type):
        report_type = get_report_type(slug)
        if file_type not in EXPORTERS:
            raise Http404
        form = ReportForm(request.GET, user=request.user, report_type=report_type)
        # The page shows what is wrong with the filters.
        page = f"{reverse('reports:report', args=[slug])}?{request.GET.urlencode()}"
        if not form.is_valid():
            return redirect(page)
        try:
            report = report_type.build(form)
        except ReportTooLarge:
            return redirect(page)
        if file_type == "pdf" and len(report.rows) > MAX_PDF_ROWS:
            messages.error(
                request,
                f"A PDF can hold {MAX_PDF_ROWS:,} rows. Choose fewer days, or use Excel or CSV.",
            )
            return redirect(page)
        return EXPORTERS[file_type](report_type, form, report)
