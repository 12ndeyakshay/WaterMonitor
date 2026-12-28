import re
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from alerts.models import Alert, ParameterThreshold
from core.models import AuditLog
from readings.models import Parameter, Reading
from stations.models import STP, Site, State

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


class SignUpTests(TestCase):
    def sign_up(self, **changes):
        data = {
            "username": "ravi",
            "first_name": "Ravi",
            "last_name": "",
            "email": "ravi@example.com",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        return self.client.post(reverse("accounts:signup"), {**data, **changes})

    def test_login_page_links_to_sign_up(self):
        self.assertContains(
            self.client.get(reverse("accounts:login")), reverse("accounts:signup")
        )
        self.assertEqual(self.client.get(reverse("accounts:signup")).status_code, 200)

    def test_visitor_becomes_a_customer_and_is_logged_in(self):
        response = self.sign_up()
        self.assertRedirects(response, reverse("dashboard:home"))
        user = User.objects.get()
        self.assertTrue(user.is_customer and user.check_password(PASSWORD))
        self.assertContains(
            self.client.get(reverse("dashboard:home")), "No STPs are assigned to you yet"
        )
        entry = AuditLog.objects.get()
        self.assertEqual((entry.user, entry.action), (user, AuditLog.Action.CREATE))
        self.assertNotIn(PASSWORD, str(entry.changes))

    def test_visitor_cannot_choose_a_role(self):
        self.sign_up(role="super_admin", is_superuser="on", is_staff="on")
        user = User.objects.get()
        self.assertTrue(user.is_customer)
        self.assertFalse(user.is_superuser or user.is_staff)

    def test_wrong_details_create_nothing(self):
        User.objects.create_user("taken")
        for changes in [
            {"username": "Taken"},
            {"email": ""},
            {"first_name": ""},
            {"password2": "different"},
            {"password1": "12345678", "password2": "12345678"},
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(self.sign_up(**changes).status_code, 200)
                self.assertEqual(User.objects.count(), 1)


class CustomerAccessTests(AccountsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.customer = cls.make_user("customer", User.Role.CUSTOMER)
        ParameterThreshold.objects.create(
            parameter=Parameter.objects.get(code="bod"), site_type="outlet", max_value=10
        )
        cls.mine = cls.make_plant("Visible")
        cls.other = cls.make_plant("Secret")

    @staticmethod
    def make_plant(name):
        stp = STP.objects.create(
            name=f"{name} STP", code=name, city="Agra", state=State.objects.first(),
            capacity_mld=5, category="ngp",
        )
        for site_type in ["inlet", "outlet"]:
            site = Site.objects.create(
                stp=stp, name=f"{name} {site_type}", code=f"{name}-{site_type}",
                site_type=site_type, expected_interval=60,
            )
            # The outlet value is above the limit, so it also opens an alert.
            Reading.objects.create(
                site=site, reading_at=timezone.now() - timedelta(minutes=5), bod=50
            )
        return stp

    def assign(self, person, *stps):
        self.client.force_login(self.admin)
        return self.client.post(
            reverse("accounts:user_stps", args=[person.pk]), {"stps": [s.pk for s in stps]}
        )

    def test_customer_sees_only_assigned_stps_everywhere(self):
        self.assign(self.customer, self.mine)
        self.client.force_login(self.customer)
        pages = [
            reverse(name)
            for name in [
                "dashboard:home", "stations:stp_list", "stations:site_list",
                "readings:reading_list", "alerts:alert_list", "alerts:threshold_list",
                "analytics:efficiency", "analytics:availability",
            ]
        ]
        pages += [
            f"/api/v1/{name}/"
            for name in ["stps", "sites", "readings", "alerts", "dashboard", "efficiency"]
        ]
        reports = self.client.get(reverse("reports:report_list"))
        report_urls = re.findall(r'href="(/reports/[^"]+)"', reports.content.decode())
        self.assertGreaterEqual(len(report_urls), 8)
        seen = 0
        for url in pages + report_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("secret", response.content.decode().lower())
                seen += "visible" in response.content.decode().lower()
        self.assertGreater(seen, 12)

    def test_customer_cannot_open_other_plants_by_address(self):
        self.assign(self.customer, self.mine)
        self.client.force_login(self.customer)
        site = self.other.sites.get(site_type="outlet")
        reading = site.readings.get()
        for item in [self.other, site, reading, Alert.objects.get(reading=reading)]:
            with self.subTest(item=item):
                self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.mine.get_absolute_url()).status_code, 200)

    def test_customer_can_only_look(self):
        self.assign(self.customer, self.mine)
        self.client.force_login(self.customer)
        for url in [
            reverse("stations:stp_create"),
            reverse("stations:stp_update", args=[self.mine.pk]),
            reverse("readings:reading_create"),
            reverse("readings:upload_list"),
            reverse("accounts:user_list"),
            reverse("accounts:user_stps", args=[self.customer.pk]),
            reverse("core:audit_log"),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        alert = Alert.objects.get(reading__site__stp=self.mine)
        response = self.client.post(alert.get_absolute_url(), {"status": "acknowledged"})
        self.assertEqual(response.status_code, 403)
        # A customer must not learn who the other customers are.
        self.assertNotContains(self.client.get(self.mine.get_absolute_url()), "Customers")

    def test_assigning_is_logged_and_can_be_taken_back(self):
        self.assertRedirects(
            self.assign(self.customer, self.mine), reverse("accounts:user_list")
        )
        self.assertEqual(
            AuditLog.objects.get().changes, {"STPs": ["", "Visible STP (VISIBLE)"]}
        )
        self.assign(self.customer)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.mine.get_absolute_url()).status_code, 404)

    def test_page_opens_with_the_current_stps_ticked(self):
        self.assign(self.customer, self.mine)
        page = self.client.get(reverse("accounts:user_stps", args=[self.customer.pk]))
        self.assertContains(page, "STPs for customer")
        self.assertContains(page, "checked", count=1)
        self.assertContains(page, "Secret STP")

    def test_set_password_page_opens(self):
        self.client.force_login(self.admin)
        page = self.client.get(
            reverse("accounts:user_set_password", args=[self.customer.pk])
        )
        self.assertContains(page, "Set password for customer")

    def test_same_page_works_for_operators_but_not_for_other_roles(self):
        self.assign(self.operator, self.mine)
        self.assertEqual(self.mine.operators.get(), self.operator)
        self.assertFalse(self.mine.customers.exists())
        self.assertEqual(self.assign(self.viewer, self.mine).status_code, 404)

    def test_editing_a_plant_keeps_its_customers(self):
        self.assign(self.customer, self.mine)
        self.client.post(
            reverse("stations:stp_update", args=[self.mine.pk]),
            {
                "name": "Visible STP", "code": "VISIBLE", "state": self.mine.state_id,
                "city": "Kanpur", "capacity_mld": 5, "category": "ngp",
                "status": "operational",
            },
        )
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.city, "Kanpur")
        self.assertEqual(self.mine.customers.get(), self.customer)

    def test_dashboard_tells_super_admins_who_is_waiting(self):
        self.client.force_login(self.admin)
        text = "Customers without an STP: 1"
        self.assertContains(self.client.get(reverse("dashboard:home")), text)
        self.assign(self.customer, self.mine)
        self.assertNotContains(self.client.get(reverse("dashboard:home")), text)
