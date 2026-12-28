from django.apps import AppConfig


class ReportsConfig(AppConfig):
    """Reports are built from the other apps' data, so there are no tables here."""

    name = "reports"
