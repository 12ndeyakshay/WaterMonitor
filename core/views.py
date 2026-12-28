from django_filters.views import FilterView

from accounts.permissions import SuperAdminRequiredMixin

from .filters import AuditLogFilter
from .models import AuditLog


class AuditLogView(SuperAdminRequiredMixin, FilterView):
    """Read-only history. There is deliberately no page to edit or delete it."""

    queryset = AuditLog.objects.select_related("user")
    filterset_class = AuditLogFilter
    template_name = "core/audit_log.html"
    context_object_name = "entries"
    paginate_by = 25
