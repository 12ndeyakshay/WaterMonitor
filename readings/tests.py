from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import AuditLog
from stations.models import STP, Site, State

from .models import Parameter, Reading, RefusedDuplicate


class ReadingsTestCase(TestCase):
    """Two STPs with an inlet each. The operator is assigned to the first."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("admin", role=User.Role.SUPER_ADMIN)
        cls.operator = User.objects.create_user("operator", role=User.Role.OPERATOR)
        cls.viewer = User.objects.create_user("viewer", role=User.Role.VIEWER)
        cls.site = cls.make_site("Kanpur", "UP-01")
        cls.other_site = cls.make_site("Pune", "MH-01")
        cls.site.stp.operators.add(cls.operator)
        cls.reading = Reading.objects.create(
            site=cls.site, reading_at=cls.ist(2026, 1, 10, 9, 30), ph="7.2", bod="180"
        )
        cls.other_reading = Reading.objects.create(
            site=cls.other_site, reading_at=cls.ist(2026, 1, 12, 9, 30), cod="300"
        )

    @staticmethod
    def make_site(city, code):
        stp = STP.objects.create(
            name=f"{city} STP",
            code=code,
            city=city,
            state=State.objects.first(),
            capacity_mld=10,
            category="ngp",
        )
        return Site.objects.create(
            stp=stp, name=f"{city} inlet", code=f"{code}-IN", site_type="inlet"
        )

    @staticmethod
    def ist(*parts):
        return timezone.make_aware(datetime(*parts))

    def setUp(self):
        self.client.force_login(self.operator)

    def data(self, **changes):
        return {
            "site": self.site.pk,
            "reading_at_0": "2026-01-11",
            "reading_at_1": "10:00",
            "ph": "7.10",
            "bod": "175.5",
            **changes,
        }

    def add(self, **changes):
        return self.client.post(reverse("readings:reading_create"), self.data(**changes))


class ParameterTests(ReadingsTestCase):
    def test_every_measurement_column_has_a_parameter(self):
        codes = list(Parameter.objects.values_list("code", flat=True))
        self.assertEqual(codes, Reading.PARAMETER_FIELDS)

    def test_changed_unit_appears_on_the_form(self):
        Parameter.objects.filter(code="totalizer").update(unit="KL")
        response = self.client.get(reverse("readings:reading_create"))
        self.assertContains(response, "Totalizer (KL)")

    def test_unit_can_be_edited_in_django_admin(self):
        self.client.force_login(self.admin)
        parameter = Parameter.objects.get(code="totalizer")
        url = reverse("admin:readings_parameter_change", args=[parameter.pk])
        self.client.post(url, {"name": "Totalizer", "unit": "KL"})
        parameter.refresh_from_db()
        self.assertEqual(parameter.unit, "KL")


class ReadingEntryTests(ReadingsTestCase):
    def test_add_reading(self):
        response = self.add()
        reading = Reading.objects.get(bod="175.5")
        self.assertRedirects(response, reading.get_absolute_url())
        self.assertEqual(reading.created_by, self.operator)
        self.assertIsNone(reading.cod)  # Blank means not measured, not zero.
        # 10:00 in India is 04:30 in UTC.
        self.assertEqual(
            reading.reading_at, datetime(2026, 1, 11, 4, 30, tzinfo=dt_timezone.utc)
        )

    def test_zero_is_a_real_value(self):
        self.add(flow="0")
        reading = Reading.objects.get(bod="175.5")
        self.assertEqual(reading.flow, 0)
        self.assertContains(self.client.get(reading.get_absolute_url()), "0.000")

    def test_impossible_values_are_rejected(self):
        for field, value in [
            ("ph", "14.1"),
            ("ph", "-1"),
            ("bod", "-0.1"),
            ("cod", "abc"),
            ("temperature", "101"),
            ("reading_at_0", "2026-02-30"),
        ]:
            with self.subTest(field=field, value=value):
                form = self.add(**{field: value}).context["form"]
                self.assertIn(field.removesuffix("_0"), form.errors)

    def test_future_time_is_rejected(self):
        tomorrow = timezone.localtime() + timedelta(days=1)
        response = self.add(reading_at_0=tomorrow.strftime("%Y-%m-%d"))
        self.assertContains(response, "The reading time is in the future.")

    def test_reading_without_any_value_is_rejected(self):
        self.assertContains(self.add(ph="", bod=""), "at least one parameter")

    def test_edit_form_shows_indian_time(self):
        response = self.client.get(
            reverse("readings:reading_update", args=[self.reading.pk])
        )
        self.assertContains(response, 'value="2026-01-10"')
        self.assertContains(response, 'value="09:30"')

    def test_edit_reading(self):
        self.client.post(
            reverse("readings:reading_update", args=[self.reading.pk]),
            self.data(bod="99"),
        )
        self.reading.refresh_from_db()
        self.assertEqual(self.reading.bod, Decimal("99"))

    def test_inactive_site_does_not_accept_new_readings(self):
        Site.objects.filter(pk=self.site.pk).update(is_active=False)
        self.assertIn("site", self.add().context["form"].errors)
        # Correcting an old reading is still possible.
        response = self.client.post(
            reverse("readings:reading_update", args=[self.reading.pk]), self.data()
        )
        self.assertRedirects(response, self.reading.get_absolute_url())


class DuplicateTests(ReadingsTestCase):
    def test_refused_duplicate_is_counted(self):
        self.add(reading_at_0="2026-01-10", reading_at_1="09:30")
        refused = RefusedDuplicate.objects.get()
        self.assertEqual(
            (refused.site, refused.reading_at), (self.site, self.reading.reading_at)
        )
        # Other mistakes, and a good reading, are not duplicates.
        for changes in [{"ph": "15"}, {"reading_at_0": ""}, {"site": ""}, {}]:
            self.add(**changes)
        self.assertEqual(RefusedDuplicate.objects.count(), 1)

    def test_same_site_and_time_is_rejected(self):
        self.add()
        self.assertContains(self.add(), "already exists")
        self.assertEqual(self.site.readings.count(), 2)

    def test_edit_cannot_create_a_duplicate(self):
        self.add()
        response = self.client.post(
            reverse("readings:reading_update", args=[self.reading.pk]), self.data()
        )
        self.assertContains(response, "already exists")

    def test_database_blocks_duplicates_and_ignores_seconds(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Reading.objects.create(
                site=self.site, reading_at=self.ist(2026, 1, 10, 9, 30, 45), ph="7"
            )


class LastDataReceivedTests(ReadingsTestCase):
    def assert_last(self, site, expected):
        site.refresh_from_db()
        self.assertEqual(site.last_data_received, expected)

    def test_follows_the_newest_reading(self):
        first = self.reading.reading_at
        self.assert_last(self.site, first)
        self.add(reading_at_0="2025-12-01")  # Older: nothing changes.
        self.assert_last(self.site, first)
        self.add()  # Newer
        self.assert_last(self.site, self.ist(2026, 1, 11, 10, 0))
        Reading.objects.get(reading_at=self.ist(2026, 1, 11, 10, 0)).delete()
        self.assert_last(self.site, first)

    def test_moving_a_reading_updates_both_sites(self):
        moved_time = self.reading.reading_at
        Reading.objects.filter(pk=self.other_reading.pk).delete()
        self.reading.site = self.other_site
        self.reading.save()
        self.assert_last(self.site, None)
        self.assert_last(self.other_site, moved_time)


class ReadingListTests(ReadingsTestCase):
    def setUp(self):
        self.client.force_login(self.viewer)

    def test_filters(self):
        for query in [
            {"q": "kanpur"},
            {"stp": self.site.stp_id},
            {"site": self.site.pk},
            {"to_date": "2026-01-10"},
            {"parameter": "bod"},
        ]:
            with self.subTest(query=query):
                response = self.client.get(reverse("readings:reading_list"), query)
                self.assertQuerySetEqual(response.context["readings"], [self.reading])
        for query, count in [
            ({"site_type": "outlet"}, 0),
            ({"from_date": "2026-01-10"}, 2),
        ]:
            with self.subTest(query=query):
                response = self.client.get(reverse("readings:reading_list"), query)
                self.assertEqual(len(response.context["readings"]), count)

    def test_date_filter_uses_indian_days(self):
        # 00:30 on 15 January in India is still 14 January in UTC.
        reading = Reading.objects.create(
            site=self.site, reading_at=self.ist(2026, 1, 15, 0, 30), ph="7"
        )
        response = self.client.get(
            reverse("readings:reading_list"), {"from_date": "2026-01-15"}
        )
        self.assertQuerySetEqual(response.context["readings"], [reading])

    def test_parameter_filter_shows_one_column(self):
        response = self.client.get(
            reverse("readings:reading_list"), {"parameter": "bod"}
        )
        self.assertEqual([p.code for p in response.context["parameters"]], ["bod"])

    def test_number_of_queries_does_not_grow_with_rows(self):
        def count_queries():
            with CaptureQueriesContext(connection) as queries:
                self.client.get(reverse("readings:reading_list"))
            return len(queries)

        before = count_queries()
        for hour in range(10):
            Reading.objects.create(
                site=self.site, reading_at=self.ist(2026, 1, 20, hour), ph="7"
            )
        self.assertEqual(count_queries(), before)


class PermissionTests(ReadingsTestCase):
    def test_operator_sees_only_assigned_stps(self):
        response = self.client.get(reverse("readings:reading_list"))
        self.assertQuerySetEqual(response.context["readings"], [self.reading])
        self.assertNotContains(response, "Pune")  # Also not in the drop-downs.
        for page in ["reading_detail", "reading_update"]:
            url = reverse(f"readings:{page}", args=[self.other_reading.pk])
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_operator_cannot_add_to_another_stp(self):
        form = self.add(site=self.other_site.pk).context["form"]
        self.assertIn("site", form.errors)

    def test_viewer_is_read_only(self):
        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.get(self.reading.get_absolute_url()).status_code, 200
        )
        self.assertEqual(self.add().status_code, 403)
        url = reverse("readings:reading_update", args=[self.reading.pk])
        self.assertEqual(self.client.post(url, self.data()).status_code, 403)

    def test_only_super_admin_can_delete(self):
        url = reverse("readings:reading_delete", args=[self.reading.pk])
        for person in [self.operator, self.viewer]:
            self.client.force_login(person)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(url)
        self.assertFalse(Reading.objects.filter(pk=self.reading.pk).exists())

    def test_pages_require_login(self):
        self.client.logout()
        response = self.client.get(reverse("readings:reading_list"))
        self.assertEqual(response.status_code, 302)


class HistoryProtectionTests(ReadingsTestCase):
    def setUp(self):
        self.client.force_login(self.admin)

    def test_stp_with_readings_cannot_be_deleted(self):
        response = self.client.post(
            reverse("stations:stp_delete", args=[self.site.stp_id]), follow=True
        )
        self.assertContains(response, "cannot be deleted")
        self.assertTrue(STP.objects.filter(pk=self.site.stp_id).exists())
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_site_with_readings_keeps_its_stp_and_type(self):
        self.client.post(
            reverse("stations:site_update", args=[self.site.pk]),
            {
                "stp": self.other_site.stp_id,
                "site_type": "outlet",
                "name": "New name",
                "code": "UP-01-IN",
            },
        )
        stp_id = self.site.stp_id
        self.site.refresh_from_db()
        self.assertEqual(self.site.name, "New name")
        self.assertEqual((self.site.stp_id, self.site.site_type), (stp_id, "inlet"))

    def test_changes_are_logged_in_indian_time(self):
        self.client.post(
            reverse("readings:reading_update", args=[self.reading.pk]),
            self.data(ph="7.2", bod="99"),
        )
        self.client.post(reverse("readings:reading_delete", args=[self.reading.pk]))
        deleted, updated = AuditLog.objects.all()
        self.assertEqual(
            updated.changes,
            {
                "Reading date and time (IST)": ["10 Jan 2026, 09:30", "11 Jan 2026, 10:00"],
                "BOD": ["180.00", "99.00"],
            },
        )
        self.assertEqual(deleted.changes["BOD (mg/L)"], ["99.00", ""])
