from django import forms
from django.core.validators import FileExtensionValidator
from django.db.models import Q

from core.forms import BootstrapFormMixin, DateAndTimeWidget
from stations.models import Site

from .importer import MAX_FILE_SIZE
from .models import Parameter, Reading


class SiteChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, site):
        return f"{site.stp.name} - {site.get_site_type_display()} ({site.code})"


class ReadingForm(BootstrapFormMixin, forms.ModelForm):
    site = SiteChoiceField(queryset=Site.objects.none())
    reading_at = forms.SplitDateTimeField(
        label="Reading date and time (IST)", widget=DateAndTimeWidget
    )

    class Meta:
        model = Reading
        fields = ["site", "reading_at", *Reading.PARAMETER_FIELDS]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        # Only active sites the user may see, plus the site already chosen.
        self.fields["site"].queryset = (
            Site.objects.visible_to(user)
            .filter(Q(is_active=True) | Q(pk=self.instance.site_id))
            .select_related("stp")
        )
        for parameter in Parameter.objects.all():
            self.fields[parameter.code].label = str(parameter)


class UploadForm(BootstrapFormMixin, forms.Form):
    """First checks on an uploaded file. importer.py checks the contents."""

    file = forms.FileField(
        label="CSV or Excel file",
        validators=[FileExtensionValidator(["csv", "xlsx"])],
        widget=forms.FileInput(attrs={"accept": ".csv,.xlsx"}),
        help_text="Up to 5 MB and 10,000 rows.",
    )

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > MAX_FILE_SIZE:
            raise forms.ValidationError("The file is larger than 5 MB.")
        return file
