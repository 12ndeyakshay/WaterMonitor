from django import forms

from accounts.models import User
from core.forms import BootstrapFormMixin

from .models import STP, Site


class OperatorChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, user):
        label = f"{user} ({user.username})" if user.get_full_name() else user.username
        return label if user.is_active else f"{label} - inactive"


class STPForm(BootstrapFormMixin, forms.ModelForm):
    operators = OperatorChoiceField(
        queryset=User.objects.filter(role=User.Role.OPERATOR),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text=STP._meta.get_field("operators").help_text,
    )

    class Meta:
        model = STP
        fields = [
            "name",
            "code",
            "state",
            "city",
            "address",
            "capacity_mld",
            "phase",
            "category",
            "status",
            "installation_date",
            "operators",
        ]
        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
            "installation_date": forms.DateInput(),
        }


class SiteForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Site
        fields = [
            "stp",
            "site_type",
            "name",
            "code",
            "installation_date",
            "expected_interval",
        ]
        widgets = {"installation_date": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.readings.exists():
            # Changing these would silently change what old readings mean.
            for name in ["stp", "site_type"]:
                self.fields[name].disabled = True
                self.fields[name].help_text = "Locked because this site has readings."
