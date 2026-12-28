from django.urls import path

from . import views

app_name = "analytics"

urlpatterns = [
    path("efficiency/", views.EfficiencyView.as_view(), name="efficiency"),
    path(
        "efficiency/<int:pk>/",
        views.EfficiencyDetailView.as_view(),
        name="efficiency_detail",
    ),
    path("availability/", views.AvailabilityView.as_view(), name="availability"),
]
