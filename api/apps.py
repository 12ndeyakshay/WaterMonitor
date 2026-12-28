from django.apps import AppConfig


class ApiConfig(AppConfig):
    """Lets other programs read WaterMonitor data as JSON."""

    name = "api"
