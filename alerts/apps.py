from django.apps import AppConfig


class AlertsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "alerts"
    verbose_name = "Limits and alerts"

    def ready(self):
        # Runs once at start-up and switches on the check in signals.py.
        from . import signals  # noqa: F401
