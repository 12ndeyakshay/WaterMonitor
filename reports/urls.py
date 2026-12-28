from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.ReportListView.as_view(), name="report_list"),
    path("<slug:slug>/", views.ReportView.as_view(), name="report"),
    path("<slug:slug>/export/<str:file_type>/", views.ReportExportView.as_view(), name="export"),
]
