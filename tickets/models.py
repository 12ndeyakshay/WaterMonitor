from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.models import TimeStampedModel
from readings.models import Parameter
from stations.models import Site


class TicketQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The same rule as for STPs. Tickets are internal, so customers see none."""
        if user.is_customer:
            return self.none()
        return self.filter(user.stp_rule("site__stp__"))

    def unresolved(self):
        return self.exclude(status=Ticket.Status.RESOLVED)


class Ticket(TimeStampedModel):
    """A sensor, or a whole site, that somebody has to look at."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        RESOLVED = "resolved", "Resolved"

    class Problem(models.TextChoices):
        SILENT = "silent", "No data"
        STUCK = "stuck", "Same value"
        JUMPS = "jumps", "Sudden changes"
        OTHER = "other", "Reported by a person"

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="tickets")
    parameter = models.ForeignKey(
        Parameter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
        help_text="Leave empty if the problem is about the whole site.",
    )
    problem = models.CharField(
        max_length=10, choices=Problem.choices, default=Problem.OTHER
    )
    description = models.TextField(max_length=2000)
    status = models.CharField(
        max_length=15, choices=Status.choices, default=Status.OPEN, db_index=True
    )
    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tickets",
    )
    resolved_at = models.DateTimeField(null=True, blank=True, editable=False)

    objects = TicketQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        # The same fault must not open a second ticket while one is unresolved.
        constraints = [
            models.UniqueConstraint(
                fields=["site", "parameter"],
                condition=Q(parameter__isnull=False) & ~Q(status="resolved"),
                name="one_unresolved_ticket_per_sensor",
            ),
            models.UniqueConstraint(
                fields=["site"],
                condition=Q(parameter__isnull=True, problem="silent")
                & ~Q(status="resolved"),
                name="one_unresolved_ticket_per_silent_site",
            ),
        ]

    def __str__(self):
        return f"Ticket {self.pk}: {self.subject}, {self.site.name}"

    def get_absolute_url(self):
        return reverse("tickets:ticket_detail", args=[self.pk])

    @property
    def subject(self):
        return f"{self.parameter.name} sensor" if self.parameter else "Whole site"

    @property
    def is_resolved(self):
        return self.status == self.Status.RESOLVED

    def has_unresolved_twin(self):
        """Is there another unresolved ticket for the same sensor or silent site?"""
        twins = Ticket.objects.unresolved().filter(site=self.site, parameter=self.parameter)
        if self.parameter is None:
            if self.problem != self.Problem.SILENT:
                return False
            twins = twins.filter(problem=self.Problem.SILENT)
        return twins.exclude(pk=self.pk).exists()

    def set_status(self, status):
        self.status = status
        self.resolved_at = timezone.now() if self.is_resolved else None

    def can_be_managed_by(self, user):
        """Super Admins and operators assign tickets. Check "visible_to" as well."""
        return user.can_enter_readings

    def can_be_worked_on_by(self, user):
        """A technician works on their own tickets, until these are resolved."""
        return user.is_technician and self.technician_id == user.pk and not self.is_resolved


class TicketEvent(models.Model):
    """One step in the history of a ticket: who did what, and when."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="events")
    # Empty when the system did it, or when the user no longer exists.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="ticket_events",
    )
    is_automatic = models.BooleanField(default=False)
    action = models.CharField(max_length=250)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField("time", auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"{self.action}: ticket {self.ticket_id}"
