"""Main URL list. Each app keeps its own URLs in its own urls.py."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("alerts/", include("alerts.urls")),
    path("api/", include("api.urls")),
    path("analytics/", include("analytics.urls")),
    path("readings/", include("readings.urls")),
    path("reports/", include("reports.urls")),
    path("sensors/", include("trust.urls")),
    path("tickets/", include("tickets.urls")),
    path("", include("stations.urls")),
    path("", include("core.urls")),
    path("", include("dashboard.urls")),
]
