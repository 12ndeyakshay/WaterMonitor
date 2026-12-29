from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import CreateView, FormView, ListView, UpdateView

from core.audit import AuditedFormMixin, record
from core.models import AuditLog

from .forms import (
    AdminSetPasswordForm,
    AssignSTPsForm,
    LoginForm,
    OwnPasswordChangeForm,
    SignUpForm,
    UserCreateForm,
    UserFilterForm,
    UserUpdateForm,
)
from .models import User
from .permissions import SuperAdminRequiredMixin


# --- Pages for every user ----------------------------------------------------


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


# Every other page needs a login. This one must open without.
@method_decorator(login_not_required, name="dispatch")
class SignUpView(CreateView):
    """Lets a visitor create a customer account and logs them in."""

    form_class = SignUpForm
    template_name = "accounts/signup.html"
    success_url = reverse_lazy("dashboard:home")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self.success_url)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        with transaction.atomic():
            response = super().form_valid(form)
            record(
                self.object,
                AuditLog.Action.CREATE,
                self.object,
                {"Role": ["", self.object.get_role_display()]},
            )
        login(self.request, self.object)
        messages.success(self.request, "Your account was created.")
        return response


class PasswordChangeView(SuccessMessageMixin, auth_views.PasswordChangeView):
    template_name = "form_page.html"
    form_class = OwnPasswordChangeForm
    success_url = reverse_lazy("dashboard:home")
    success_message = "Your password was changed."
    extra_context = {
        "page_title": "Change password",
        "submit_label": "Change password",
        "cancel_url": reverse_lazy("dashboard:home"),
    }


# --- User management (Super Admin only) --------------------------------------


class UserListView(SuperAdminRequiredMixin, ListView):
    template_name = "accounts/user_list.html"
    context_object_name = "users"
    paginate_by = 20

    def get_queryset(self):
        users = User.objects.annotate(
            operator_count=Count("assigned_stps", distinct=True),
            customer_count=Count("customer_stps", distinct=True),
            technician_count=Count("technician_stps", distinct=True),
        ).order_by("username")
        self.filter_form = UserFilterForm(self.request.GET)
        if not self.filter_form.is_valid():
            return users

        filters = self.filter_form.cleaned_data
        # Each word must match somewhere, so "asha rao" finds Asha Rao.
        for word in filters["q"].split():
            users = users.filter(
                Q(username__icontains=word)
                | Q(first_name__icontains=word)
                | Q(last_name__icontains=word)
                | Q(email__icontains=word)
            )
        if filters["role"]:
            users = users.filter(role=filters["role"])
        if filters["status"]:
            users = users.filter(is_active=filters["status"] == "active")
        return users

    def get_context_data(self, **kwargs):
        return super().get_context_data(filter_form=self.filter_form, **kwargs)


class UserCreateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, CreateView
):
    model = User
    form_class = UserCreateForm
    template_name = "form_page.html"
    success_url = reverse_lazy("accounts:user_list")
    success_message = "User %(username)s was created."
    extra_context = {
        "page_title": "Add user",
        "submit_label": "Create user",
        "cancel_url": success_url,
    }


class UserUpdateView(
    SuperAdminRequiredMixin, AuditedFormMixin, SuccessMessageMixin, UpdateView
):
    model = User
    form_class = UserUpdateForm
    template_name = "form_page.html"
    # Django would otherwise call this "user" and hide the logged-in user.
    context_object_name = "managed_user"
    success_url = reverse_lazy("accounts:user_list")
    success_message = "User %(username)s was updated."
    extra_context = {
        "page_title": "Edit user",
        "submit_label": "Save changes",
        "cancel_url": success_url,
    }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["editing_self"] = self.object.pk == self.request.user.pk
        return kwargs


class UserSetPasswordView(SuperAdminRequiredMixin, FormView):
    form_class = AdminSetPasswordForm
    template_name = "form_page.html"
    success_url = reverse_lazy("accounts:user_list")

    def dispatch(self, request, *args, **kwargs):
        # Your own password goes through the page that asks for the old one.
        if request.user.pk == kwargs["pk"]:
            return redirect("accounts:password_change")
        return super().dispatch(request, *args, **kwargs)

    @cached_property  # Looked up once, the first time it is needed.
    def managed_user(self):
        return get_object_or_404(User, pk=self.kwargs["pk"])

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.managed_user}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            page_title=f"Set password for {self.managed_user.username}",
            submit_label="Set password",
            cancel_url=self.success_url,
            **kwargs,
        )

    def form_valid(self, form):
        with transaction.atomic():
            form.save()
            # Records that it changed, never the password itself.
            record(
                self.request.user,
                AuditLog.Action.UPDATE,
                self.managed_user,
                {"Password": ["", "Changed"]},
            )
        messages.success(
            self.request, f"Password for {self.managed_user.username} was changed."
        )
        return super().form_valid(form)


class UserSTPsView(SuperAdminRequiredMixin, FormView):
    """Assign STPs to one operator, customer or technician."""

    form_class = AssignSTPsForm
    template_name = "form_page.html"
    success_url = reverse_lazy("accounts:user_list")

    @cached_property
    def managed_user(self):
        # Other roles see every STP, so there is nothing to assign to them.
        people = User.objects.filter(role__in=User.ASSIGNED_ROLES)
        return get_object_or_404(people, pk=self.kwargs["pk"])

    def get_initial(self):
        return {"stps": self.managed_user.own_stps.all()}

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            page_title=f"STPs for {self.managed_user.username}",
            submit_label="Save",
            cancel_url=self.success_url,
            **kwargs,
        )

    def form_valid(self, form):
        def names():
            return ", ".join(str(stp) for stp in self.managed_user.own_stps.all())

        with transaction.atomic():
            before = names()
            self.managed_user.own_stps.set(form.cleaned_data["stps"])
            after = names()
            if before != after:
                record(
                    self.request.user,
                    AuditLog.Action.UPDATE,
                    self.managed_user,
                    {"STPs": [before, after]},
                )
        messages.success(
            self.request, f"STPs for {self.managed_user.username} were saved."
        )
        return super().form_valid(form)


class UserToggleActiveView(SuperAdminRequiredMixin, View):
    """
    Activate or deactivate a user.

    Users are never deleted, so records they created keep their author.
    """

    http_method_names = ["post"]  # A plain link must never change data.

    def post(self, request, pk):
        managed_user = get_object_or_404(User, pk=pk)
        if managed_user == request.user:
            messages.error(request, "You cannot deactivate your own account.")
        else:
            old, new = ("Yes", "No") if managed_user.is_active else ("No", "Yes")
            with transaction.atomic():
                managed_user.is_active = not managed_user.is_active
                managed_user.save()
                record(
                    request.user,
                    AuditLog.Action.UPDATE,
                    managed_user,
                    {"Active": [old, new]},
                )
            state = "activated" if managed_user.is_active else "deactivated"
            messages.success(request, f"User {managed_user.username} was {state}.")
        return redirect("accounts:user_list")
