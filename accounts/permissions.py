"""Role checks that any view in the project can reuse."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied

from .models import User


class RoleRequiredMixin(LoginRequiredMixin):
    """
    Allow a view only for the roles listed in "allowed_roles".

    Visitors who are not logged in go to the login page. Logged-in users with
    the wrong role get a "403 Access denied" page.
    """

    allowed_roles = ()

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.role not in self.allowed_roles:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class SuperAdminRequiredMixin(RoleRequiredMixin):
    allowed_roles = (User.Role.SUPER_ADMIN,)
