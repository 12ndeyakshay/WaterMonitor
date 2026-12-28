from django.contrib import admin

from .models import State

# STPs and sites are not listed here on purpose. They are managed on the
# WaterMonitor pages, which write every change to the audit log.


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    search_fields = ["name"]
