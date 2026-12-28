from django.views.generic import TemplateView

from stations.models import STP

from .forms import DashboardForm
from .services import build_dashboard


class DashboardView(TemplateView):
    """Every role may open it. Operators only see their assigned STPs."""

    template_name = "dashboard/dashboard.html"

    def get_context_data(self, **kwargs):
        user = self.request.user
        form = DashboardForm(self.request.GET, user=user)
        dashboard = None
        if form.is_valid():
            dashboard = build_dashboard(
                form.chosen_stps(), form.start, form.end, form.cleaned_data["site_type"]
            )
        return super().get_context_data(
            form=form,
            dashboard=dashboard,
            has_stps=STP.objects.visible_to(user).exists(),
            **kwargs,
        )
