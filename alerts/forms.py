from django import forms

from core.forms import BootstrapFormMixin

from .models import Alert, ParameterThreshold


class ThresholdForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ParameterThreshold
        fields = [
            "parameter",
            "site_type",
            "stp",
            "min_value",
            "max_value",
            "source",
            "is_active",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["stp"].empty_label = "All STPs"


class AlertStatusForm(BootstrapFormMixin, forms.Form):
    status = forms.ChoiceField(label="New status")
    note = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Required when resolving: say what was found or done.",
    )

    def __init__(self, *args, alert, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [
            (status.value, status.label) for status in alert.next_statuses
        ]

    def clean(self):
        data = super().clean()
        if data.get("status") == Alert.Status.RESOLVED and not data.get("note"):
            self.add_error("note", "Please say what was found or done.")
        return data
