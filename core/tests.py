from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from alerts.models import Alert, ParameterThreshold
from readings.models import Reading
from stations.models import STP, Site, State

from .models import AuditLog

PASSWORD = "Test-only-pass-482"


class AuditLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("admin", role=User.Role.SUPER_ADMIN)
        cls.viewer = User.objects.create_user("viewer", role=User.Role.VIEWER)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_only_super_admins_can_read_it(self):
        self.assertEqual(self.client.get(reverse("core:audit_log")).status_code, 200)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("core:audit_log")).status_code, 403)

    def test_user_changes_are_logged_without_passwords(self):
        self.client.post(
            reverse("accounts:user_create"),
            {
                "username": "asha",
                "role": "operator",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        asha = User.objects.get(username="asha")
        self.client.post(
            reverse("accounts:user_set_password", args=[asha.pk]),
            {"new_password1": PASSWORD + "x", "new_password2": PASSWORD + "x"},
        )
        self.client.post(reverse("accounts:user_toggle_active", args=[asha.pk]))

        asha.refresh_from_db()
        self.assertEqual(AuditLog.objects.count(), 3)
        logged = str(list(AuditLog.objects.values()))
        self.assertNotIn(PASSWORD, logged)
        self.assertNotIn(asha.password, logged)

    def test_page_shows_and_filters_entries(self):
        self.client.post(reverse("accounts:user_toggle_active", args=[self.viewer.pk]))
        url = reverse("core:audit_log")
        self.assertContains(self.client.get(url), "Yes → No")
        for query, count in [
            ({"q": "viewer"}, 1),
            ({"action": "delete"}, 0),
            ({"from_date": "2000-01-01", "to_date": "2000-01-02"}, 0),
        ]:
            with self.subTest(query=query):
                entries = self.client.get(url, query).context["entries"]
                self.assertEqual(len(entries), count)


class DemoDataTests(TestCase):
    def load(self):
        output = StringIO()
        call_command("load_demo_data", stdout=output)
        return output.getvalue()

    def test_demo_data_is_complete_and_valid(self):
        output = self.load()
        self.assertEqual((STP.objects.count(), Site.objects.count()), (6, 12))
        self.assertGreater(Reading.objects.count(), 3500)
        for reading in Reading.objects.all()[:200]:
            reading.full_clean()
        self.assertEqual(
            set(Alert.objects.values_list("status", flat=True)), set(Alert.Status.values)
        )
        password = output.split()[-1]
        for role, username in [("super_admin", "demo_admin"), ("viewer", "demo_viewer")]:
            user = User.objects.get(username=username)
            self.assertEqual(user.role, role)
            self.assertTrue(user.check_password(password))

    def test_password_is_different_every_time(self):
        first = self.load().split()[-1]
        # Start again with an empty database.
        Reading.objects.all().delete()
        ParameterThreshold.objects.all().delete()
        STP.objects.all().delete()
        User.objects.all().delete()
        self.assertNotEqual(self.load().split()[-1], first)

    def test_demo_data_never_mixes_with_existing_plants(self):
        STP.objects.create(
            name="Real STP", code="REAL-1", city="Agra", state=State.objects.first(),
            capacity_mld=5, category="ngp",
        )
        with self.assertRaises(CommandError):
            self.load()
        self.assertEqual((STP.objects.count(), User.objects.count()), (1, 0))
