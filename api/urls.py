from django.contrib.auth.decorators import login_required
from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from . import views

app_name = "api"

# "v1" allows a future version 2 without breaking programs that use this one.
urlpatterns = [
    path("v1/stps/", views.STPListView.as_view(), name="stp_list"),
    path("v1/stps/<int:pk>/", views.STPDetailView.as_view(), name="stp_detail"),
    path("v1/sites/", views.SiteListView.as_view(), name="site_list"),
    path("v1/readings/", views.ReadingListView.as_view(), name="reading_list"),
    path("v1/readings/<int:pk>/", views.ReadingDetailView.as_view(), name="reading_detail"),
    path("v1/alerts/", views.AlertListView.as_view(), name="alert_list"),
    path("v1/dashboard/", views.DashboardView.as_view(), name="dashboard"),
    path("v1/efficiency/", views.EfficiencyView.as_view(), name="efficiency"),
    path("v1/token/", views.TokenView.as_view(), name="token"),
    # The documentation is generated from the views above.
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "docs/",
        login_required(SpectacularSwaggerView.as_view(url_name="api:schema")),
        name="docs",
    ),
]
