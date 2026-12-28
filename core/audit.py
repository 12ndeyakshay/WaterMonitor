"""Helpers that write to the audit log."""

from datetime import datetime

from django.db import transaction
from django.utils import timezone

from .models import AuditLog


def record(user, action, obj, changes=None):
    """Add one line to the audit log."""
    return AuditLog.objects.create(
        user=user,
        action=action,
        object_type=str(obj._meta.verbose_name),
        object_id=obj.pk,
        object_label=str(obj)[:255],
        changes=changes or {},
    )


def describe(obj, field_names):
    """Return {"Field label": "readable value"} as stored in the database."""
    obj = type(obj)._base_manager.get(pk=obj.pk)
    values = {}
    for name in field_names:
        field = obj._meta.get_field(name)
        if field.many_to_many:
            value = ", ".join(sorted(str(item) for item in getattr(obj, name).all()))
        elif field.choices:
            value = getattr(obj, f"get_{name}_display")()
        else:
            value = getattr(obj, name)
        if isinstance(value, datetime):
            value = timezone.localtime(value).strftime("%d %b %Y, %H:%M")
        label = str(field.verbose_name)
        values[label[:1].upper() + label[1:]] = "" if value is None else str(value)
    return values


class AuditedFormMixin:
    """
    Put this before CreateView or UpdateView to log every save.

    Only fields listed in the form's Meta.fields are logged. Password boxes are
    not in that list, so passwords never reach the audit log.
    """

    def form_valid(self, form):
        fields = form._meta.fields
        creating = form.instance.pk is None
        before = {} if creating else describe(form.instance, fields)

        # Atomic: the record and its log line are saved together or not at all.
        with transaction.atomic():
            response = super().form_valid(form)
            changes = {
                label: [before.get(label, ""), new]
                for label, new in describe(self.object, fields).items()
                if before.get(label, "") != new
            }
            if creating:
                record(self.request.user, AuditLog.Action.CREATE, self.object, changes)
            elif changes:
                record(self.request.user, AuditLog.Action.UPDATE, self.object, changes)
        return response
