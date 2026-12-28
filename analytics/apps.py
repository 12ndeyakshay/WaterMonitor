from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    """Calculations only. This app has no database tables of its own."""

    name = "analytics"
    verbose_name = "Efficiency and data availability"
