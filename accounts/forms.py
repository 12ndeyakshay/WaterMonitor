from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    SetPasswordForm,
    UserCreationForm,
)

from core.forms import BootstrapFormMixin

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
