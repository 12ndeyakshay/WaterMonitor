from django.urls import path

from . import views

app_name = "alerts"

urlpatterns = [
    path("", views.AlertListView.as_view(), name="alert_list"),
    path("<int:pk>/", views.AlertDetailView.as_view(), name="alert_detail"),
    path("limits/", views.ThresholdListView.as_view(), name="threshold_list"),
    path("limits/add/", views.ThresholdCreateView.as_view(), name="threshold_create"),
    path(
        "limits/<int:pk>/edit/",
        views.ThresholdUpdateView.as_view(),
        name="threshold_update",
    ),
    path(
        "limits/<int:pk>/delete/",
        views.ThresholdDeleteView.as_view(),
        name="threshold_delete",
    ),
    path("limits/check/", views.CheckReadingsView.as_view(), name="threshold_check"),
]
