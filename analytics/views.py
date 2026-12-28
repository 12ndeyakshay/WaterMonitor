from django.shortcuts import get_object_or_404
from django.views.generic import ListView, TemplateView

from readings.models import Parameter
from stations.models import STP, Site

from .availability import availability_by_site, availability_by_stp
from .efficiency import EFFICIENCY_PARAMETERS, efficiency_by_stp, find_pairs, summarise
from .forms import AvailabilityForm, EfficiencyDetailForm, EfficiencyForm

# Every role may open these pages. Operators only see their assigned STPs.


class EfficiencyView(TemplateView):
    """Average inlet, outlet and reduction for every STP."""

    template_name = "analytics/efficiency.html"

    def get_context_data(self, **kwargs):
        form = EfficiencyForm(self.request.GET, user=self.request.user)
        rows = []
        if form.is_valid():
            rows = efficiency_by_stp(
                form.chosen_stps(), form.start, form.end, form.cleaned_data["window"]
            )
        return super().get_context_data(
            form=form,
            rows=rows,
            parameters=Parameter.objects.filter(code__in=EFFICIENCY_PARAMETERS),
            **kwargs,
        )


class EfficiencyDetailView(ListView):
    """Every matched pair of readings behind one STP's result."""

    template_name = "analytics/efficiency_detail.html"
    context_object_name = "pairs"
    paginate_by = 25

    def get_queryset(self):
        self.stp = get_object_or_404(
            STP.objects.visible_to(self.request.user), pk=self.kwargs["pk"]
        )
        self.form = EfficiencyDetailForm(self.request.GET)
        if not self.form.is_valid():
            return []
        chosen = self.form.cleaned_data
        pairs = find_pairs([self.stp], self.form.start, self.form.end, chosen["window"])
        return pairs[self.stp.pk][chosen["parameter"]][::-1]  # Newest first

    def get_context_data(self, **kwargs):
        parameter = None
        if self.form.is_valid():
            parameter = Parameter.objects.get(code=self.form.cleaned_data["parameter"])
        return super().get_context_data(
            stp=self.stp,
            form=self.form,
            parameter=parameter,
            summary=summarise(self.object_list),
            **kwargs,
        )


class AvailabilityView(TemplateView):
    template_name = "analytics/availability.html"

    def get_context_data(self, **kwargs):
        form = AvailabilityForm(self.request.GET, user=self.request.user)
        site_rows = []
        if form.is_valid():
            site_rows = availability_by_site(
                Site.objects.filter(stp__in=form.chosen_stps()), form.start, form.end
            )
        return super().get_context_data(
            form=form,
            site_rows=site_rows,
            stp_rows=availability_by_stp(site_rows),
            unscheduled=sum(row.status == "unscheduled" for row in site_rows),
            **kwargs,
        )
