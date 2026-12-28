from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("audit-log/", views.AuditLogView.as_view(), name="audit_log"),
]
