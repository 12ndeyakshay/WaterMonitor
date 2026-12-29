from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from alerts.models import Alert, ParameterThreshold
from core.management.commands import simulate_readings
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
    def load(self, *options):
        output = StringIO()
        call_command("load_demo_data", *options, stdout=output)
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
        # Docker starts with this option every time, so it must not be an error.
        self.assertIn("already has data", self.load("--if-empty"))
        self.assertEqual((STP.objects.count(), User.objects.count()), (1, 0))

    def test_readings_can_be_15_minutes_apart(self):
        self.load("--days=2", "--minutes=15")
        site = Site.objects.get(code="DEMO-01-IN")
        self.assertEqual(site.expected_interval, 15)
        times = list(site.readings.order_by("reading_at").values_list("reading_at", flat=True))
        gaps = [later - earlier for earlier, later in zip(times, times[1:])]
        self.assertEqual(min(gaps), timedelta(minutes=15))


class SimulateReadingsTests(TestCase):
    def setUp(self):
        call_command("load_demo_data", "--days=1", stdout=StringIO())
        Reading.objects.all().delete()
        # Use one fixed time, in case a quarter hour passes during the test.
        self.slot = simulate_readings.current_slot()
        patcher = mock.patch.object(
            simulate_readings, "current_slot", side_effect=lambda: self.slot
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # On PostgreSQL this would close the connection that the test itself uses.
        patcher = mock.patch.object(simulate_readings, "close_old_connections")
        patcher.start()
        self.addCleanup(patcher.stop)

    def simulate(self):
        call_command("simulate_readings", stdout=StringIO())

    def test_each_round_adds_one_reading_per_site(self):
        self.slot -= timedelta(minutes=15)
        self.simulate()
        self.simulate()  # The same quarter hour again adds nothing.
        # 12 sites, but one of them is the example of an offline site.
        self.assertEqual(Reading.objects.count(), 11)
        self.slot += timedelta(minutes=15)
        self.simulate()
        self.assertEqual(Reading.objects.count(), 22)
        self.assertFalse(Reading.objects.filter(site__code="DEMO-04-OUT").exists())
        for reading in Reading.objects.all():
            reading.full_clean()

        site = Site.objects.get(code="DEMO-01-IN")
        self.assertEqual(site.last_data_received, self.slot)
        newest, older = site.readings.order_by("-reading_at")
        self.assertGreater(newest.totalizer, older.totalizer)

    def test_bad_values_open_alerts(self):
        self.simulate()
        # This plant's outlet is always far above the example limits.
        self.assertTrue(Alert.objects.filter(reading__site__code="DEMO-05-OUT").exists())

    def test_other_plants_are_never_touched(self):
        stp = STP.objects.create(
            name="Real STP", code="REAL-1", city="Agra", state=State.objects.first(),
            capacity_mld=5, category="ngp",
        )
        site = Site.objects.create(stp=stp, name="In", code="REAL-1-IN", site_type="inlet")
        self.simulate()
        self.assertFalse(site.readings.exists())
