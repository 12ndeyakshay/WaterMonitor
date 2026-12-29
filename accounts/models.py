from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from rest_framework.authtoken.models import Token


class WaterMonitorUserManager(UserManager):
    """Makes "python manage.py createsuperuser" create a Super Admin."""

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields["role"] = User.Role.SUPER_ADMIN
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    """
    A person who can log in.

    AbstractUser already provides username, password, first_name, last_name,
    email, is_active, date_joined and last_login. We add a role.
    """

    class Role(models.TextChoices):
        SUPER_ADMIN = "super_admin", "Super Admin"
        OPERATOR = "operator", "Operator"
        VIEWER = "viewer", "Viewer"
        CUSTOMER = "customer", "Customer"
        TECHNICIAN = "technician", "Technician"

    # New users get the least powerful role unless someone chooses otherwise.
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.VIEWER)
    updated_at = models.DateTimeField(auto_now=True)

    objects = WaterMonitorUserManager()

    class Meta:
        ordering = ["username"]

    def save(self, *args, **kwargs):
        # The role is the single source of truth. Django's own two admin flags
        # always follow it, so they can never disagree with the role.
        self.is_staff = self.is_superuser = self.is_super_admin
        # Django keeps a new password here until the user is saved.
        password_changed = self._password is not None
        super().save(*args, **kwargs)
        # A stolen API token must not survive a new password.
        if password_changed or not self.is_active:
            Token.objects.filter(user=self).delete()

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def is_super_admin(self):
        return self.role == self.Role.SUPER_ADMIN

    @property
    def is_operator(self):
        return self.role == self.Role.OPERATOR

    @property
    def is_viewer(self):
        return self.role == self.Role.VIEWER

    @property
    def is_customer(self):
        return self.role == self.Role.CUSTOMER

    @property
    def is_technician(self):
        return self.role == self.Role.TECHNICIAN

    # Roles that see only the STPs a Super Admin assigned to them.
    ASSIGNED_ROLES = (Role.OPERATOR, Role.CUSTOMER, Role.TECHNICIAN)

    @property
    def sees_assigned_stps_only(self):
        return self.role in self.ASSIGNED_ROLES

    @property
    def own_stps(self):
        """The STPs assigned to this operator, customer or technician."""
        if self.is_customer:
            return self.customer_stps
        return self.technician_stps if self.is_technician else self.assigned_stps

    def stp_rule(self, path=""):
        """
        The filter behind every "visible_to": which STPs this user may see.

        "path" leads from a table to its STP, for example "site__stp__".
        """
        if self.is_operator:
            return models.Q(**{f"{path}operators": self})
        if self.is_customer:
            return models.Q(**{f"{path}customers": self})
        if self.is_technician:
            return models.Q(**{f"{path}technicians": self})
        return models.Q()  # Super Admins and viewers: no restriction

    @property
    def can_enter_readings(self):
        return self.is_super_admin or self.is_operator
