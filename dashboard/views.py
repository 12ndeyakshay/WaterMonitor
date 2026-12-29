from django.views.generic import TemplateView

from accounts.models import User
from stations.models import STP

from .forms import DashboardForm
from .services import build_dashboard, sensor_health


class DashboardView(TemplateView):
    """Every role may open it. Operators and customers only see their own STPs."""

    template_name = "dashboard/dashboard.html"

    def get_context_data(self, **kwargs):
        user = self.request.user
        form = DashboardForm(self.request.GET, user=user)
        dashboard = sensors = None
        if form.is_valid():
            dashboard = build_dashboard(
                form.chosen_stps(), form.start, form.end, form.cleaned_data["site_type"]
            )
            sensors = sensor_health(form.chosen_stps(), form.cleaned_data["site_type"])
        return super().get_context_data(
            form=form,
            dashboard=dashboard,
            sensors=sensors,
            has_stps=STP.objects.visible_to(user).exists(),
            waiting_customers=self.count_waiting_customers(),
            **kwargs,
        )

    def count_waiting_customers(self):
        """Active customers without an STP. Only Super Admins can help them."""
        if not self.request.user.is_super_admin:
            return 0
        return User.objects.filter(
            role=User.Role.CUSTOMER, is_active=True, customer_stps=None
        ).count()
