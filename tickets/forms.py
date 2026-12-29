from django import forms
from django.db.models import Q

from accounts.models import User
from core.forms import BootstrapFormMixin
from stations.models import Site

from .models import Ticket

DUPLICATE = "This sensor already has a ticket that is not resolved."


class TicketCreateForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ["site", "parameter", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["site"].queryset = Site.objects.visible_to(user).filter(is_active=True)
        self.fields["parameter"].empty_label = "Whole site"

    def clean(self):
        data = super().clean()
        if data.get("site") and data.get("parameter"):
            if Ticket(site=data["site"], parameter=data["parameter"]).has_unresolved_twin():
                raise forms.ValidationError(DUPLICATE)
        return data


class TicketUpdateForm(BootstrapFormMixin, forms.Form):
    """Change the status, the technician, or only add a note."""

    status = forms.ChoiceField()
    technician = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        empty_label="Nobody yet",
        help_text="Technicians assigned to this STP.",
    )
    note = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text="Required when resolving: say what was found and done.",
    )

    def __init__(self, *args, ticket, user, **kwargs):
        self.ticket = ticket
        super().__init__(
            *args,
            initial={"status": ticket.status, "technician": ticket.technician},
            **kwargs,
        )
        self.fields["status"].choices = Ticket.Status.choices
        if ticket.can_be_managed_by(user):
            self.fields["technician"].queryset = User.objects.filter(
                Q(role=User.Role.TECHNICIAN, is_active=True, technician_stps=ticket.site.stp)
                | Q(pk=ticket.technician_id)  # Stays possible, even without the STP
            ).distinct()
        else:
            del self.fields["technician"]

    def clean(self):
        data = super().clean()
        status = data.get("status")
        if self.errors:
            return data
        self.status_changed = status != self.ticket.status
        self.technician_changed = (
            "technician" in data and data["technician"] != self.ticket.technician
        )
        if not (self.status_changed or self.technician_changed or data["note"]):
            raise forms.ValidationError("Nothing was changed.")
        if self.status_changed and status == Ticket.Status.RESOLVED and not data["note"]:
            self.add_error("note", "Please say what was found and done.")
        if self.ticket.is_resolved and self.status_changed:
            if self.ticket.has_unresolved_twin():
                self.add_error("status", DUPLICATE)
        return data

    def save(self, user):
        """Save the ticket and add one line to its history."""
        ticket, data = self.ticket, self.cleaned_data
        actions = []
        if self.technician_changed:
            ticket.technician = data["technician"]
            actions.append(
                f"Assigned to {ticket.technician}" if ticket.technician else "Unassigned"
            )
        if self.status_changed:
            was_resolved = ticket.is_resolved
            ticket.set_status(data["status"])
            label = ticket.get_status_display()
            actions.append("Reopened" if was_resolved else label)
        ticket.save()
        ticket.events.create(
            user=user, action=", ".join(actions) or "Note", note=data["note"]
        )
