from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from readings.models import Reading
from readings.tests import ReadingsTestCase
from stations.models import Site

from .availability import availability_by_site, availability_by_stp, site_status
from .efficiency import calculate_efficiency, efficiency_by_stp, find_pairs


class FormulaTests(SimpleTestCase):
    def test_formula(self):
        for inlet, outlet, expected in [
            (200, 20, 90),
            (200, 0, 100),
            (100, 100, 0),
            (100, 150, -50),  # The outlet is worse than the inlet.
            (0, 10, None),
            (None, 10, None),
            (100, None, None),
        ]:
            with self.subTest(inlet=inlet, outlet=outlet):
                self.assertEqual(calculate_efficiency(inlet, outlet), expected)


class AnalyticsTestCase(ReadingsTestCase):
    """
    Adds an outlet to the Kanpur STP. All test readings are in March 2026,
    away from the two January readings made by ReadingsTestCase.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.stp = cls.site.stp
        cls.outlet = Site.objects.create(
            stp=cls.stp, name="Kanpur outlet", code="UP-01-OUT", site_type="outlet"
        )

    def read(self, site, day, hour, minute=0, **values):
        return Reading.objects.create(
            site=site, reading_at=self.ist(2026, 3, day, hour, minute), **values
        )


class EfficiencyTests(AnalyticsTestCase):
    def calculate(self, window=60, first=1, last=31):
        """Return the summaries of the Kanpur STP for days in March."""
        start = self.ist(2026, 3, first)
        end = self.ist(2026, 3, last) + timedelta(days=1)
        self.pairs = find_pairs([self.stp], start, end, window)[self.stp.pk]
        [row] = efficiency_by_stp([self.stp], start, end, window)
        self.overall = row["overall"]
        return row["summaries"]

    def test_all_three_parameters(self):
        self.read(self.site, 1, 9, bod=200, cod=400, tss=100)
        self.read(self.outlet, 1, 9, 30, bod=20, cod=80, tss=30)
        result = self.calculate()
        self.assertEqual(
            [result[code].efficiency for code in ["bod", "cod", "tss"]], [90, 80, 70]
        )
        self.assertEqual(self.overall, 80)

    def test_period_uses_averages(self):
        self.read(self.site, 1, 9, bod=100)
        self.read(self.outlet, 1, 9, bod=50)
        self.read(self.site, 2, 9, bod=300)
        self.read(self.outlet, 2, 9, bod=30)
        bod = self.calculate()["bod"]
        self.assertEqual((bod.count, bod.inlet, bod.outlet), (2, 200, 40))
        self.assertEqual(bod.efficiency, 80)

    def test_unrelated_times_are_not_compared(self):
        self.read(self.site, 1, 9, bod=200)
        self.read(self.outlet, 1, 10, 1, bod=20)
        self.assertIsNone(self.calculate(window=60)["bod"].efficiency)
        self.assertEqual(self.calculate(window=120)["bod"].efficiency, 90)

    def test_gap_equal_to_the_window_is_accepted(self):
        self.read(self.site, 1, 9, bod=200)
        self.read(self.outlet, 1, 10, bod=20)
        self.assertEqual(self.calculate(window=60)["bod"].count, 1)

    def test_closest_inlet_reading_is_used(self):
        self.read(self.site, 1, 8, bod=500)
        self.read(self.site, 1, 9, bod=200)
        self.read(self.site, 1, 10, bod=100)
        self.read(self.outlet, 1, 9, 10, bod=20)
        self.read(self.outlet, 1, 9, 30, bod=20)  # A tie: the earlier one wins.
        self.calculate()
        self.assertEqual([pair.inlet for pair in self.pairs["bod"]], [200, 200])

    def test_other_stps_are_never_used(self):
        self.read(self.other_site, 1, 9, bod=200)
        self.read(self.outlet, 1, 9, bod=20)
        self.assertEqual(self.calculate()["bod"].count, 0)

    def test_missing_value_falls_back_to_the_next_closest(self):
        self.read(self.site, 1, 9, cod=400)  # No BOD here
        self.read(self.site, 1, 9, 40, bod=200)
        self.read(self.outlet, 1, 9, bod=20, cod=40)
        self.read(self.outlet, 2, 9, ph=7)
        result = self.calculate()
        self.assertEqual(result["bod"].efficiency, 90)
        self.assertEqual(result["cod"].count, 1)
        self.assertIsNone(result["tss"].efficiency)

    def test_zero_inlet_is_left_out(self):
        self.read(self.site, 1, 9, bod=0)
        self.read(self.outlet, 1, 9, bod=5)
        bod = self.calculate()["bod"]
        self.assertEqual((bod.count, bod.efficiency), (0, None))
        self.assertIsNone(self.overall)

    def test_match_across_midnight_at_the_edge_of_the_period(self):
        self.read(self.site, 4, 23, 50, bod=200)
        self.read(self.outlet, 5, 0, 10, bod=20)
        self.assertEqual(self.calculate(first=5, last=5)["bod"].count, 1)
        self.assertEqual(self.calculate(first=4, last=4)["bod"].count, 0)


class AvailabilityTests(AnalyticsTestCase):
    def setUp(self):
        super().setUp()
        self.set_schedule(self.site, 60, "2026-01-01")
        self.set_schedule(self.outlet, 1440, "2026-01-01")

    @staticmethod
    def set_schedule(site, interval, installed):
        Site.objects.filter(pk=site.pk).update(
            expected_interval=interval, installation_date=installed
        )

    def calculate(self, first=1, last=1, now=None):
        results = availability_by_site(
            Site.objects.all(),
            self.ist(2026, 3, first),
            self.ist(2026, 3, last) + timedelta(days=1),
            now or self.ist(2026, 4, 1),
        )
        self.stps = availability_by_stp(results)
        return {result.site: result for result in results}

    def test_each_site_uses_its_own_interval(self):
        for hour in range(18):
            self.read(self.site, 1, hour, ph=7)
        self.read(self.outlet, 1, 23, 59, ph=7)
        results = self.calculate()
        inlet, outlet = results[self.site], results[self.outlet]
        self.assertEqual((inlet.expected, inlet.received, inlet.missing), (24, 18, 6))
        self.assertEqual(inlet.percent, 75)
        self.assertEqual((outlet.expected, outlet.received), (1, 1))

        kanpur = next(row for row in self.stps if row["stp"] == self.stp)
        self.assertEqual((kanpur["expected"], kanpur["received"]), (25, 19))
        self.assertEqual((kanpur["missing"], kanpur["percent"]), (6, 76))

    def test_extra_readings_do_not_hide_gaps(self):
        for minute in range(30):
            self.read(self.site, 1, 5, minute, ph=7)
        self.assertEqual(self.calculate()[self.site].received, 1)

    def test_site_without_a_schedule_has_no_percentage(self):
        result = self.calculate()[self.other_site]
        self.assertEqual(result.status, "unscheduled")
        self.assertIsNone(result.expected)
        self.assertIsNone(result.missing)
        self.assertIsNone(result.percent)

    def test_unfinished_slot_and_future_are_not_counted(self):
        self.read(self.site, 1, 10, 5, ph=7)
        result = self.calculate(last=5, now=self.ist(2026, 3, 1, 10, 30))[self.site]
        self.assertEqual((result.expected, result.received), (10, 0))

    def test_counting_starts_when_the_site_starts(self):
        self.set_schedule(self.site, 60, "2026-03-02")
        self.assertEqual(self.calculate(1, 3)[self.site].expected, 48)
        self.assertIsNone(self.calculate(1, 1)[self.site].percent)

    def test_first_reading_is_the_start_without_an_installation_date(self):
        self.set_schedule(self.other_site, 60, None)
        Reading.objects.filter(site=self.other_site).delete()
        self.read(self.other_site, 1, 20, 30, ph=7)
        result = self.calculate()[self.other_site]
        self.assertEqual((result.expected, result.received), (4, 1))

    def test_inactive_sites_are_left_out(self):
        Site.objects.filter(pk=self.site.pk).update(is_active=False)
        self.assertNotIn(self.site, self.calculate())

    def test_online_and_offline(self):
        now = self.ist(2026, 3, 1, 12)
        self.site.expected_interval = 60
        for last, expected in [
            (now, "online"),
            (now - timedelta(minutes=120), "online"),
            (now - timedelta(minutes=121), "offline"),
            (None, "offline"),
        ]:
            with self.subTest(last=last):
                self.site.last_data_received = last
                self.assertEqual(site_status(self.site, now), expected)


class AnalyticsPageTests(AnalyticsTestCase):
    MARCH = {"from_date": "2026-03-01", "to_date": "2026-03-31"}

    def setUp(self):
        super().setUp()
        self.read(self.site, 1, 9, bod=200)
        self.read(self.outlet, 1, 9, 20, bod=30)
        self.efficiency = reverse("analytics:efficiency")
        self.availability = reverse("analytics:availability")
        self.detail = reverse("analytics:efficiency_detail", args=[self.stp.pk])

    def test_efficiency_page_and_details(self):
        response = self.client.get(self.efficiency, self.MARCH)
        self.assertContains(response, "85.0%")
        self.assertContains(response, f"{self.detail}?from_date=2026-03-01")
        response = self.client.get(self.detail, self.MARCH)
        self.assertContains(response, "85.0%")
        [pair] = response.context["pairs"]
        self.assertEqual((pair.inlet, pair.minutes_apart), (Decimal(200), 20))
        # A narrower window leaves the pair out.
        response = self.client.get(self.detail, {**self.MARCH, "window": 15})
        self.assertContains(response, "could be matched")

    def test_pages_open_without_any_choices(self):
        today = timezone.localdate()
        for url, days in [(self.efficiency, 30), (self.detail, 30), (self.availability, 7)]:
            with self.subTest(url=url):
                form = self.client.get(url).context["form"]
                self.assertEqual(form.cleaned_data["to_date"], today)
                self.assertEqual((form.end - form.start).days, days)

    def test_bad_periods_show_an_error(self):
        for query in [
            {"from_date": "2026-03-02", "to_date": "2026-03-01"},
            {"from_date": "2020-01-01", "to_date": "2026-03-01"},
            {"from_date": "0001-01-01", "to_date": "0001-01-01"},
            {"to_date": "9999-12-31"},
            {"from_date": "hello"},
        ]:
            for url in [self.efficiency, self.detail, self.availability]:
                with self.subTest(query=query, url=url):
                    response = self.client.get(url, query)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.context["form"].errors)

    def test_operator_sees_only_assigned_stps(self):
        rows = self.client.get(self.efficiency, self.MARCH).context["rows"]
        self.assertEqual([row["stp"] for row in rows], [self.stp])
        rows = self.client.get(self.availability, self.MARCH).context["site_rows"]
        self.assertCountEqual([row.site for row in rows], [self.site, self.outlet])
        url = reverse("analytics:efficiency_detail", args=[self.other_site.stp_id])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_viewer_sees_all_and_can_filter(self):
        self.client.force_login(self.viewer)
        for query, count in [({}, 2), ({"stp": self.stp.pk}, 1)]:
            response = self.client.get(self.efficiency, {**self.MARCH, **query})
            self.assertEqual(len(response.context["rows"]), count)
            response = self.client.get(self.availability, {**self.MARCH, **query})
            self.assertEqual(len(response.context["stp_rows"]), count)

    def test_interval_is_set_on_the_site_page(self):
        self.client.force_login(self.admin)
        self.client.post(
            reverse("stations:site_update", args=[self.outlet.pk]),
            {"name": "Kanpur outlet", "code": "UP-01-OUT", "expected_interval": "60"},
        )
        self.assertContains(self.client.get(self.outlet.get_absolute_url()), "Every hour")

    def test_pages_require_login(self):
        self.client.logout()
        for url in [self.efficiency, self.detail, self.availability]:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_number_of_queries_does_not_depend_on_the_number_of_stps(self):
        self.client.force_login(self.viewer)
        urls = [self.efficiency, self.availability]

        def count_queries():
            counts = []
            for url in urls:
                with CaptureQueriesContext(connection) as queries:
                    self.client.get(url, self.MARCH)
                counts.append(len(queries))
            return counts

        before = count_queries()
        for number in range(3):
            site = self.make_site(f"Extra{number}", f"EX-{number}")
            self.read(site, 1, 9, bod=100)
        self.assertEqual(count_queries(), before)
