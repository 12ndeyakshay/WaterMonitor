"""Form helpers shared by every app."""

from django import forms


class DateAndTimeWidget(forms.SplitDateTimeWidget):
    """A calendar box and a clock box for one date-and-time field."""

    def __init__(self, attrs=None):
        super().__init__(
            attrs,
            date_format="%Y-%m-%d",
            time_format="%H:%M",
            date_attrs={"aria-label": "Date"},
            time_attrs={"aria-label": "Time"},
        )
        date_box, time_box = self.widgets
        date_box.input_type = "date"
        time_box.input_type = "time"


class BootstrapFormMixin:
    """Give every field in a form the matching Bootstrap CSS class."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label_suffix = ""  # Show "Email" instead of "Email:"
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxSelectMultiple):
                css_class = "checkbox-list"  # Styled in static/css/app.css
            elif isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            elif isinstance(widget, forms.Select):
                css_class = "form-select"
            else:
                css_class = "form-control"
            if isinstance(widget, forms.DateInput):
                # Use the browser's calendar, which needs year-month-day.
                widget.input_type = "date"
                widget.format = "%Y-%m-%d"
            existing = widget.attrs.get("class", "")
            widget.attrs["class"] = f"{existing} {css_class}".strip()


class FilterForm(BootstrapFormMixin, forms.Form):
    """Base form for the filter panels made with django-filter."""
