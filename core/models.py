from django.conf import settings
from django.db import models


class TimeStampedModel(models.Model):
    """Adds created and updated times to any model that inherits from it."""

    created_at = models.DateTimeField("created", auto_now_add=True)
    updated_at = models.DateTimeField("updated", auto_now=True)

    class Meta:
        abstract = True  # No table of its own.


class AuditLog(models.Model):
    """One line of history: who did what, to which record, and when."""

    class Action(models.TextChoices):
        CREATE = "create", "Created"
        UPDATE = "update", "Updated"
        DELETE = "delete", "Deleted"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,  # History outlives the account.
        null=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=10, choices=Action.choices)
    # The record is described in text, so the line still makes sense after the
    # record itself is deleted.
    object_type = models.CharField("record type", max_length=50)
    object_id = models.BigIntegerField()
    object_label = models.CharField("record", max_length=255)
    # {"City": ["old value", "new value"]}
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField("time", auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.get_action_display()} {self.object_type} {self.object_label}"
