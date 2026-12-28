from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .models import User

PASSWORD = "Test-only-pass-482"


class AccountsTestCase(TestCase):
    """Creates one user of each role for the tests below."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = cls.make_user("admin", User.Role.SUPER_ADMIN)
        cls.operator = cls.make_user("operator", User.Role.OPERATOR)
        cls.viewer = cls.make_user("viewer", User.Role.VIEWER)

    @staticmethod
    def make_user(username, role):
        return User.objects.create_user(username, password=PASSWORD, role=role)


class RoleTests(AccountsTestCase):
    def test_new_users_are_viewers_by_default(self):
        self.assertTrue(User.objects.create_user("new", password=PASSWORD).is_viewer)

    def test_createsuperuser_command_makes_a_super_admin(self):
        call_command(
            "createsuperuser", username="boss", email="", interactive=False, verbosity=0
        )
        self.assertTrue(User.objects.get(username="boss").is_super_admin)

    def test_django_admin_flags_follow_the_role(self):
        self.assertTrue(self.admin.is_superuser and self.admin.is_staff)
        self.admin.role = User.Role.VIEWER
        self.admin.save()
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_superuser or self.admin.is_staff)


class LoginTests(AccountsTestCase):
    def log_in(self, username, password=PASSWORD):
        return self.client.post(
            reverse("accounts:login"), {"username": username, "password": password}
        )

    def test_pages_require_login(self):
        for name in ["dashboard:home", "accounts:password_change", "accounts:user_list"]:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertRedirects(
                    response, f"{reverse('accounts:login')}?next={reverse(name)}"
                )

    def test_login_with_correct_password(self):
        self.assertRedirects(self.log_in("viewer"), reverse("dashboard:home"))

    def test_login_with_wrong_password(self):
        self.assertContains(self.log_in("viewer", "wrong"), "Please enter a correct")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_inactive_user_cannot_log_in(self):
        User.objects.filter(pk=self.viewer.pk).update(is_active=False)
        self.log_in("viewer")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout(self):
        self.client.force_login(self.viewer)
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_form_has_csrf_protection(self):
        client = self.client_class(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:login"), {"username": "viewer", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 403)

    def test_change_own_password(self):
        self.client.force_login(self.viewer)
        response = self.client.post(
            reverse("accounts:password_change"),
            {
                "old_password": PASSWORD,
                "new_password1": "Another-pass-917",
                "new_password2": "Another-pass-917",
            },
        )
        self.assertRedirects(response, reverse("dashboard:home"))
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password("Another-pass-917"))


class UserManagementTests(AccountsTestCase):
    def setUp(self):
        self.client.force_login(self.admin)

    def test_other_roles_cannot_open_user_management(self):
        pages = [
            reverse("accounts:user_list"),
            reverse("accounts:user_create"),
            reverse("accounts:user_update", args=[self.admin.pk]),
            reverse("accounts:user_set_password", args=[self.admin.pk]),
        ]
        for person in [self.operator, self.viewer]:
            self.client.force_login(person)
            for page in pages:
                with self.subTest(user=person.username, page=page):
                    self.assertEqual(self.client.get(page).status_code, 403)

    def test_other_roles_cannot_deactivate_users(self):
        self.client.force_login(self.operator)
        response = self.client.post(
            reverse("accounts:user_toggle_active", args=[self.viewer.pk])
        )
        self.assertEqual(response.status_code, 403)
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.is_active)

    def test_create_user(self):
        response = self.client.post(
            reverse("accounts:user_create"),
            {
                "username": "asha",
                "role": User.Role.OPERATOR,
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        asha = User.objects.get(username="asha")
        self.assertTrue(asha.is_operator)
        self.assertTrue(asha.check_password(PASSWORD))

    def test_edit_user_role(self):
        self.client.post(
            reverse("accounts:user_update", args=[self.viewer.pk]),
            {"username": "viewer", "role": User.Role.OPERATOR},
        )
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.is_operator)

    def test_super_admin_cannot_remove_own_access(self):
        self.client.post(
            reverse("accounts:user_update", args=[self.admin.pk]),
            {"username": "admin", "role": User.Role.VIEWER},
        )
        self.client.post(reverse("accounts:user_toggle_active", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_super_admin and self.admin.is_active)

    def test_deactivating_a_user_ends_their_session(self):
        viewer_browser = self.client_class()
        viewer_browser.force_login(self.viewer)
        self.client.post(reverse("accounts:user_toggle_active", args=[self.viewer.pk]))
        response = viewer_browser.get(reverse("dashboard:home"))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next=/")

    def test_toggle_does_not_accept_plain_links(self):
        response = self.client.get(
            reverse("accounts:user_toggle_active", args=[self.viewer.pk])
        )
        self.assertEqual(response.status_code, 405)

    def test_set_password_for_another_user(self):
        self.client.post(
            reverse("accounts:user_set_password", args=[self.viewer.pk]),
            {"new_password1": "Another-pass-917", "new_password2": "Another-pass-917"},
        )
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.check_password("Another-pass-917"))

    def test_search_and_filters(self):
        User.objects.filter(pk=self.viewer.pk).update(
            first_name="Asha", last_name="Rao", is_active=False
        )
        for query in [{"q": "asha rao"}, {"role": "viewer"}, {"status": "inactive"}]:
            with self.subTest(query=query):
                response = self.client.get(reverse("accounts:user_list"), query)
                self.assertQuerySetEqual(response.context["users"], [self.viewer])

    def test_list_is_paginated_and_keeps_filters(self):
        for number in range(25):
            self.make_user(f"extra{number:02}", User.Role.VIEWER)
        response = self.client.get(reverse("accounts:user_list"), {"role": "viewer"})
        self.assertEqual(len(response.context["users"]), 20)
        self.assertContains(response, "?role=viewer&amp;page=2")

    def test_django_admin_site_pages_open(self):
        for page in [
            reverse("admin:accounts_user_changelist"),
            reverse("admin:accounts_user_add"),
            reverse("admin:accounts_user_change", args=[self.viewer.pk]),
        ]:
            with self.subTest(page=page):
                self.assertEqual(self.client.get(page).status_code, 200)


class ErrorPageTests(AccountsTestCase):
    def test_not_found_page(self):
        for logged_in in [False, True]:
            if logged_in:
                self.client.force_login(self.viewer)
            with self.subTest(logged_in=logged_in):
                self.assertContains(
                    self.client.get("/missing/"), "Page not found", status_code=404
                )
