from django import forms

from analytics.forms import PeriodForm, STPPeriodForm
from core.forms import BootstrapFormMixin
from readings.models import Parameter

from .checks import STATUSES
from .models import SensorRule

# Every single value is checked, so long periods would make the page slow.
MAX_DAYS = 31


class SensorListForm(STPPeriodForm):
    default_days = 7
    max_days = MAX_DAYS

    parameter = forms.ModelChoiceField(
        queryset=Parameter.objects.all(), required=False, empty_label="Any parameter"
    )
    status = forms.ChoiceField(
        choices=[("", "Any status"), *STATUSES.items()], required=False
    )


class SensorDetailForm(PeriodForm):
    default_days = 7
    max_days = MAX_DAYS


class SensorRuleForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = SensorRule
        fields = ["stuck_hours", "zero_is_normal", "jump_percent", "expected_interval"]
