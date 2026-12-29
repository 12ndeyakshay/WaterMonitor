from django.urls import path

from . import views

app_name = "tickets"

urlpatterns = [
    path("", views.TicketListView.as_view(), name="ticket_list"),
    path("add/", views.TicketCreateView.as_view(), name="ticket_create"),
    path("check/", views.CheckNowView.as_view(), name="ticket_check"),
    path("technicians/", views.TechnicianListView.as_view(), name="technician_list"),
    path("<int:pk>/", views.TicketDetailView.as_view(), name="ticket_detail"),
]
