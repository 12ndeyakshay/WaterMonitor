from django.urls import path

from . import views

app_name = "trust"

urlpatterns = [
    path("", views.SensorListView.as_view(), name="sensor_list"),
    path(
        "<int:pk>/<slug:code>/", views.SensorDetailView.as_view(), name="sensor_detail"
    ),
    path("checks/", views.SensorRuleListView.as_view(), name="rule_list"),
    path("checks/<int:pk>/edit/", views.SensorRuleUpdateView.as_view(), name="rule_update"),
]
