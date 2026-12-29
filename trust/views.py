from django.contrib.messages.views import SuccessMessageMixin
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import ListView, TemplateView, UpdateView

from accounts.permissions import SuperAdminRequiredMixin
from core.audit import AuditedFormMixin
from readings.models import Parameter
from stations.models import Site

from .checks import STATUSES, check_sensors
from .forms import SensorDetailForm, SensorListForm, SensorRuleForm
from .models import SensorRule

# Every role may open the health pages, for the STPs they are allowed to see.


class SensorListView(ListView):
    """The health of every sensor, the worst first."""

    template_name = "trust/sensor_list.html"
    context_object_name = "sensors"
    paginate_by = 25

    def get_queryset(self):
        self.counts = dict.fromkeys(STATUSES, 0)
        self.form = SensorListForm(self.request.GET, user=self.request.user)
        if not self.form.is_valid():
            return []
        chosen = self.form.cleaned_data
        sensors = check_sensors(
            Site.objects.filter(stp__in=self.form.chosen_stps()),
            self.form.start,
            self.form.end,
            parameter=chosen["parameter"],
        )
        for sensor in sensors:
            self.counts[sensor.status] += 1
        if chosen["status"]:
            sensors = [item for item in sensors if item.status == chosen["status"]]
        order = list(STATUSES)
        return sorted(sensors, key=lambda item: (order.index(item.status), item.score or 0))

    def get_context_data(self, **kwargs):
        return super().get_context_data(form=self.form, counts=self.counts, **kwargs)


class SensorDetailView(TemplateView):
    """One sensor: its score, a chart and every problem that was found."""

    template_name = "trust/sensor_detail.html"

    def get_context_data(self, **kwargs):
        site = get_object_or_404(
            Site.objects.visible_to(self.request.user).select_related("stp"),
            pk=self.kwargs["pk"],
        )
        parameter = get_object_or_404(Parameter, code=self.kwargs["code"])
        form = SensorDetailForm(self.request.GET)
        sensor = None
        if form.is_valid():
            found = check_sensors(
                Site.objects.filter(pk=site.pk), form.start, form.end, parameter=parameter
            )
            sensor = found[0] if found else None
        return super().get_context_data(
            site=site,
            parameter=parameter,
            rule=get_object_or_404(SensorRule, parameter=parameter),
            form=form,
            sensor=sensor,
            chart=self.chart_data(sensor) if sensor else None,
            **kwargs,
        )

    @staticmethod
    def chart_data(sensor):
        return {
            "name": str(sensor.parameter),
            "labels": [
                timezone.localtime(at).strftime("%d %b, %H:%M") for at, _, _ in sensor.points
            ],
            "values": [float(value) for _, value, _ in sensor.points],
            "suspicious": [suspicious for _, _, suspicious in sensor.points],
        }


class SensorRuleListView(ListView):
    """Everyone may see the check settings. Only Super Admins may change them."""

    queryset = SensorRule.objects.select_related("parameter")
    template_name = "trust/rule_list.html"
    context_object_name = "rules"


class SensorRuleUpdateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, UpdateView
):
    model = SensorRule
    form_class = SensorRuleForm
    template_name = "form_page.html"
    success_url = reverse_lazy("trust:rule_list")
    success_message = "The sensor checks were updated. All scores use them from now on."

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            page_title=f"Sensor checks for {self.object.parameter.name}",
            intro="Leave the hours or the percentage empty to switch that check off.",
            submit_label="Save changes",
            cancel_url=self.success_url,
            **kwargs,
        )
