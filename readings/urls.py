from django.urls import path

from . import views

app_name = "readings"

urlpatterns = [
    path("", views.ReadingListView.as_view(), name="reading_list"),
    path("add/", views.ReadingCreateView.as_view(), name="reading_create"),
    path("uploads/", views.UploadListView.as_view(), name="upload_list"),
    path("uploads/new/", views.UploadCreateView.as_view(), name="upload_create"),
    path(
        "uploads/template.<str:file_type>",
        views.UploadTemplateView.as_view(),
        name="upload_template",
    ),
    path("uploads/<int:pk>/", views.UploadDetailView.as_view(), name="upload_detail"),
    path(
        "uploads/<int:pk>/errors/",
        views.UploadErrorsView.as_view(),
        name="upload_errors",
    ),
    path("<int:pk>/", views.ReadingDetailView.as_view(), name="reading_detail"),
    path("<int:pk>/edit/", views.ReadingUpdateView.as_view(), name="reading_update"),
    path("<int:pk>/delete/", views.ReadingDeleteView.as_view(), name="reading_delete"),
]
