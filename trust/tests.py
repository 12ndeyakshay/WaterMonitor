from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core import demo
from core.models import AuditLog
from readings.models import Parameter, Reading
from readings.tests import ReadingsTestCase
from stations.models import Site

from .checks import check_sensors, find_jumps, find_stuck
from .models import SensorRule


def hourly(*values):
    """[(time, value)] with one value each hour. None leaves a gap."""
    start = datetime(2026, 3, 1)
    return [
        (start + timedelta(hours=hour), Decimal(str(value)))
        for hour, value in enumerate(values)
        if value is not None
    ]


class StuckTests(SimpleTestCase):
    def test_same_value_for_seven_hours_is_found(self):
        [run] = find_stuck(hourly(7.1, *[7.2] * 8, 7.3), 7)
        self.assertEqual((run.value, run.count, run.hours), (Decimal("7.2"), 8, 7))

    def test_shorter_repeats_are_normal(self):
        self.assertEqual(find_stuck(hourly(7.1, *[7.2] * 7, 7.3), 7), [])

    def test_a_few_readings_are_not_enough(self):
        # Three equal readings, four hours apart, can be a coincidence.
        slow = hourly(7.2, None, None, None, 7.2, None, None, None, 7.2)
        self.assertEqual(find_stuck(slow, 7), [])

    def test_every_run_is_found_also_at_the_end(self):
        points = hourly(*[7.2] * 8, 7.5, *[7.1] * 9)
        self.assertEqual([run.count for run in find_stuck(points, 7)], [8, 9])

    def test_zero_can_be_normal(self):
        stopped = hourly(*[0] * 12)
        self.assertEqual(find_stuck(stopped, 7, zero_is_normal=True), [])
        self.assertEqual(len(find_stuck(stopped, 7)), 1)

    def test_check_can_be_off_and_nothing_to_check(self):
        self.assertEqual(find_stuck(hourly(*[7] * 20), None), [])
        self.assertEqual(find_stuck([], 7), [])


class JumpTests(SimpleTestCase):
    def test_only_the_wrong_value_is_found(self):
        [jump] = find_jumps(hourly(7, 7.1, 7.2, 12, 7.1, 7, 7.2), 25)
        self.assertEqual((jump.value, jump.usual), (12, Decimal("7.1")))

    def test_drops_count_too(self):
        self.assertEqual(len(find_jumps(hourly(7, 7.1, 7.2, 3, 7.1), 25)), 1)

    def test_change_equal_to_the_limit_is_allowed(self):
        self.assertEqual(find_jumps(hourly(100, 100, 100, 125), 25), [])

    def test_too_few_earlier_values(self):
        self.assertEqual(find_jumps(hourly(7, 7, 12), 25), [])

    def test_zero_before_and_check_off(self):
        self.assertEqual(find_jumps(hourly(0, 0, 0, 50), 25), [])
        self.assertEqual(find_jumps(hourly(7, 7, 7, 12), None), [])


class TrustTestCase(ReadingsTestCase):
    """The Kanpur inlet reports every hour. All readings here are on 2 March 2026."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.site.refresh_from_db()  # Its "last data received" has changed.
        cls.site.expected_interval = 60
        cls.site.installation_date = "2026-01-01"
        cls.site.save()
        cls.site.refresh_from_db()

    def read(self, *values, code="ph", first_hour=0):
        for hour, value in enumerate(values, start=first_hour):
            if value is not None:
                Reading.objects.create(
                    site=self.site, reading_at=self.ist(2026, 3, 2, hour), **{code: value}
                )

    def check(self, hours=10, code="ph"):
        """Check the first hours of 2 March."""
        start = self.ist(2026, 3, 2)
        now = start + timedelta(hours=hours)
        found = check_sensors(
            Site.objects.filter(pk=self.site.pk), start, start + timedelta(days=1), now
        )
        return {sensor.parameter.code: sensor for sensor in found}.get(code)

    varied = [7.1, 7.2, 7.3, 7.2, 7.1, 7.3, 7.2, 7.1, 7.2, 7.3]


class ScoreTests(TrustTestCase):
    def test_every_parameter_has_a_rule(self):
        self.assertEqual(
            list(SensorRule.objects.values_list("parameter__code", flat=True)),
            Reading.PARAMETER_FIELDS,
        )

    def test_perfect_sensor(self):
        self.read(*self.varied)
        sensor = self.check()
        self.assertEqual((sensor.expected, sensor.received, sensor.missing), (10, 10, 0))
        self.assertEqual((sensor.score, sensor.status), (100, "healthy"))

    def test_missing_and_wrong_values_lower_the_score(self):
        self.read(7.1, 7.2, 7.3, 13, None, 7.3, 7.2, 7.1, 7.2, 7.3)
        sensor = self.check()
        self.assertEqual((sensor.missing, len(sensor.jumps), sensor.trusted), (1, 1, 8))
        self.assertEqual((sensor.score, sensor.status), (80, "watch"))

    def test_stuck_sensor(self):
        self.read(7.1, 7.3, *[7.2] * 8)
        sensor = self.check()
        self.assertTrue(sensor.is_stuck_now)
        self.assertEqual((sensor.score, sensor.status), (20, "attention"))

    def test_stuck_earlier_but_working_again(self):
        self.read(*[7.2] * 8, 7.1, 7.3)
        sensor = self.check()
        self.assertEqual((len(sensor.stuck), sensor.is_stuck_now), (1, False))

    def test_repeat_that_began_before_the_period(self):
        for hour in range(18, 24):
            Reading.objects.create(
                site=self.site, reading_at=self.ist(2026, 3, 1, hour), ph=7.2
            )
        self.read(7.2, 7.2)
        sensor = self.check(hours=2)
        self.assertEqual((sensor.stuck[0].count, sensor.received), (8, 2))
        self.assertEqual(sensor.score, 0)

    def test_silent_needs_more_than_two_intervals(self):
        self.read(*self.varied[:8])  # The last one is at 07:00.
        self.assertFalse(self.check(hours=9).is_silent)
        sensor = self.check(hours=10)
        self.assertEqual((sensor.is_silent, sensor.status), (True, "attention"))

    def test_one_dead_sensor_at_a_working_site(self):
        self.read(180, code="bod")
        self.read(*self.varied[1:], first_hour=1)
        self.assertEqual(self.check().status, "healthy")
        bod = self.check(code="bod")
        self.assertEqual((bod.is_silent, bod.missing), (True, 9))

    def test_silent_for_the_whole_period_is_still_listed(self):
        # The only readings are from January.
        sensor = self.check()
        self.assertEqual((sensor.score, sensor.is_silent), (0, True))
        self.assertIsNone(self.check(code="cod"))  # Never measured here

    def test_site_without_a_schedule(self):
        Site.objects.filter(pk=self.site.pk).update(expected_interval=None)
        self.read(7.1, 7.2, 7.3, 13)
        sensor = self.check()
        self.assertEqual((sensor.expected, sensor.missing), (None, None))
        self.assertEqual((sensor.score, sensor.is_silent), (75, False))

    def test_parameter_with_its_own_interval(self):
        SensorRule.objects.filter(parameter__code="bod").update(expected_interval=1440)
        self.read(180, code="bod")
        sensor = self.check(hours=24, code="bod")
        self.assertEqual((sensor.expected, sensor.score), (1, 100))

    def test_new_site_has_no_score_yet(self):
        self.read(7.1)
        sensor = self.check(hours=0.5)
        self.assertEqual((sensor.score, sensor.status), (None, "unknown"))

    def test_number_of_queries_does_not_grow(self):
        self.read(*self.varied)
        start = self.ist(2026, 1, 1)
        for sites in [Site.objects.filter(pk=self.site.pk), Site.objects.all()]:
            with CaptureQueriesContext(connection) as queries:
                check_sensors(sites, start, start + timedelta(days=20))
            self.assertEqual(len(queries), 4)


class PageTests(TrustTestCase):
    dates = {"from_date": "2026-03-02", "to_date": "2026-03-02"}

    def setUp(self):
        super().setUp()
        self.read(*[7.2] * 24)
        self.list_url = reverse("trust:sensor_list")
        self.detail_url = reverse("trust:sensor_detail", args=[self.site.pk, "ph"])

    def test_list_filters_and_counts(self):
        response = self.client.get(self.list_url, self.dates)
        self.assertContains(response, "Kanpur inlet")
        self.assertEqual(response.context["counts"]["attention"], 1)
        for query, count in [
            ({"parameter": Parameter.objects.get(code="ph").pk}, 1),
            ({"parameter": Parameter.objects.get(code="cod").pk}, 0),
            ({"status": "attention"}, 1),
            ({"status": "healthy"}, 0),
        ]:
            with self.subTest(query=query):
                response = self.client.get(self.list_url, {**self.dates, **query})
                self.assertEqual(len(response.context["sensors"]), count)

    def test_wrong_filters_show_an_error(self):
        query = {"from_date": "2026-01-01", "to_date": "2026-03-01"}
        for url in [self.list_url, self.detail_url]:
            self.assertContains(self.client.get(url, query), "Choose at most 31 days.")

    def test_detail_page(self):
        response = self.client.get(self.detail_url, self.dates)
        self.assertContains(response, "No change for 23 hours, in 24 readings")
        self.assertEqual(len(response.context["chart"]["values"]), 24)
        self.assertTrue(all(response.context["chart"]["suspicious"]))
        # Opened without dates: the last 7 days have no values at all.
        self.assertContains(self.client.get(self.detail_url), "None arrived in this period")

    def test_detail_page_without_a_sensor(self):
        url = reverse("trust:sensor_detail", args=[self.site.pk, "cod"])
        self.assertContains(self.client.get(url), "has not measured COD recently")
        Site.objects.filter(pk=self.site.pk).update(is_active=False)
        self.assertContains(self.client.get(self.detail_url), "switched off")
        for args in [[self.site.pk, "nonsense"], [99999, "ph"]]:
            response = self.client.get(reverse("trust:sensor_detail", args=args))
            self.assertEqual(response.status_code, 404)

    def test_users_see_only_their_own_plants(self):
        Reading.objects.create(
            site=self.other_site, reading_at=self.ist(2026, 3, 2, 9), ph=7
        )
        customer = User.objects.create_user("customer", role=User.Role.CUSTOMER)
        other = reverse("trust:sensor_detail", args=[self.other_site.pk, "ph"])
        for user, names, status in [
            (self.admin, {"Kanpur inlet", "Pune inlet"}, 200),
            (self.viewer, {"Kanpur inlet", "Pune inlet"}, 200),
            (self.operator, {"Kanpur inlet"}, 404),
            (customer, set(), 404),
        ]:
            with self.subTest(user=user.username):
                self.client.force_login(user)
                sensors = self.client.get(self.list_url, self.dates).context["sensors"]
                self.assertEqual({sensor.site.name for sensor in sensors}, names)
                self.assertEqual(self.client.get(other).status_code, status)

    def test_login_is_needed(self):
        self.client.logout()
        for url in [self.list_url, self.detail_url, reverse("trust:rule_list")]:
            self.assertEqual(self.client.get(url).status_code, 302)


class RuleTests(TrustTestCase):
    def setUp(self):
        self.client.force_login(self.admin)
        self.rule = SensorRule.objects.get(parameter__code="ph")
        self.url = reverse("trust:rule_update", args=[self.rule.pk])

    def test_new_settings_change_the_result(self):
        self.read(*[7.2] * 8, 7.1, 7.3)
        self.assertEqual(len(self.check().stuck), 1)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.post(self.url, {"stuck_hours": 12, "jump_percent": ""})
        self.assertEqual(self.check().stuck, [])
        entry = AuditLog.objects.get(object_type="sensor rule")
        self.assertEqual(entry.changes["Same value for (hours)"], ["7", "12"])

    def test_wrong_settings_are_refused(self):
        for data in [{"stuck_hours": 0}, {"stuck_hours": 169}, {"jump_percent": -5}]:
            with self.subTest(data=data):
                self.assertEqual(self.client.post(self.url, data).status_code, 200)
        self.rule.refresh_from_db()
        self.assertEqual((self.rule.stuck_hours, self.rule.jump_percent), (7, 25))

    def test_only_super_admins_may_change_settings(self):
        for user in [self.operator, self.viewer]:
            self.client.force_login(user)
            response = self.client.get(reverse("trust:rule_list"))
            self.assertContains(response, "7 hours")
            self.assertNotContains(response, self.url)
            for method in [self.client.get, self.client.post]:
                self.assertEqual(method(self.url).status_code, 403)


class DemoFaultTests(TestCase):
    def test_faulty_demo_sensors_are_found(self):
        # Many readings, because the jumping sensor only jumps now and then.
        call_command("load_demo_data", "--days=3", "--minutes=15", stdout=StringIO())
        now = timezone.now()
        sensors = {
            (sensor.site.code, sensor.parameter.code): sensor
            for sensor in check_sensors(Site.objects.all(), now - timedelta(days=7), now, now)
        }
        self.assertTrue(sensors[demo.STUCK_SENSOR].is_stuck_now)
        self.assertTrue(sensors[demo.DEAD_SENSOR].is_silent)
        self.assertTrue(sensors[demo.JUMPY_SENSOR].jumps)
        # The other sensors must not raise false alarms.
        faulty = {demo.STUCK_SENSOR, demo.DEAD_SENSOR, demo.JUMPY_SENSOR}
        alarms = [
            key
            for key, sensor in sensors.items()
            if key not in faulty
            and key[0] != demo.SILENT_SITE_CODE
            and (sensor.stuck or sensor.is_silent)
        ]
        self.assertEqual(alarms, [])
