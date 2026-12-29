from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    SetPasswordForm,
    UserCreationForm,
)

from core.forms import BootstrapFormMixin
from stations.models import STP

from .models import User

PROFILE_FIELDS = ["username", "first_name", "last_name", "email", "role"]


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    pass


class OwnPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    """A user changing their own password (asks for the old one)."""


class AdminSetPasswordForm(BootstrapFormMixin, SetPasswordForm):
    """A Super Admin setting a new password for somebody else."""


class UserCreateForm(BootstrapFormMixin, UserCreationForm):
    class Meta:
        model = User
        fields = PROFILE_FIELDS


class SignUpForm(BootstrapFormMixin, UserCreationForm):
    """
    A visitor creating their own account.

    There is no "role" box here: the role is always Customer, whatever a visitor
    sends. A new customer sees no data until a Super Admin assigns STPs.
    """

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Super Admins need these to recognise who is asking for access.
        for name in ["first_name", "email"]:
            self.fields[name].required = True

    def save(self, commit=True):
        self.instance.role = User.Role.CUSTOMER
        return super().save(commit)


class AssignSTPsForm(BootstrapFormMixin, forms.Form):
    """Choose which STPs one operator, customer or technician can see."""

    stps = forms.ModelMultipleChoiceField(
        label="STPs",
        queryset=STP.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text="Only the ticked STPs and their data are visible to this user.",
    )


class UserUpdateForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = PROFILE_FIELDS

    def __init__(self, *args, editing_self=False, **kwargs):
        super().__init__(*args, **kwargs)
        if editing_self:
            # Django ignores submitted values for disabled fields, so Super
            # Admins cannot remove their own access by accident.
            self.fields["role"].disabled = True
            self.fields["role"].help_text = "You cannot change your own role."


class UserFilterForm(BootstrapFormMixin, forms.Form):
    """Search box and drop-downs above the user list."""

    STATUS_CHOICES = [("", "Any status"), ("active", "Active"), ("inactive", "Inactive")]

    q = forms.CharField(
        label="Search",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Name, username or email"}),
    )
    role = forms.ChoiceField(choices=[("", "Any role"), *User.Role.choices], required=False)
    status = forms.ChoiceField(choices=STATUS_CHOICES, required=False)
