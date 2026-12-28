from django.contrib import admin

from .models import Parameter

# Readings are not listed here on purpose. They are managed on the WaterMonitor
# pages, which write every change to the audit log.


@admin.register(Parameter)
class ParameterAdmin(admin.ModelAdmin):
    """Change a display name or unit, for example the totalizer's unit."""

    list_display = ["name", "unit", "code"]
    fields = ["code", "name", "unit"]
    readonly_fields = ["code"]

    # Each parameter matches a database column, so the list itself is fixed.
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
