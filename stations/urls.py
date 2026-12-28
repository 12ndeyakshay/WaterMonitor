from django.urls import path

from . import views

app_name = "stations"

urlpatterns = [
    path("stps/", views.STPListView.as_view(), name="stp_list"),
    path("stps/add/", views.STPCreateView.as_view(), name="stp_create"),
    path("stps/<int:pk>/", views.STPDetailView.as_view(), name="stp_detail"),
    path("stps/<int:pk>/edit/", views.STPUpdateView.as_view(), name="stp_update"),
    path("stps/<int:pk>/delete/", views.STPDeleteView.as_view(), name="stp_delete"),
    path("sites/", views.SiteListView.as_view(), name="site_list"),
    path("sites/add/", views.SiteCreateView.as_view(), name="site_create"),
    path("sites/<int:pk>/", views.SiteDetailView.as_view(), name="site_detail"),
    path("sites/<int:pk>/edit/", views.SiteUpdateView.as_view(), name="site_update"),
    path(
        "sites/<int:pk>/toggle-active/",
        views.SiteToggleActiveView.as_view(),
        name="site_toggle_active",
    ),
]
