from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from alerts.models import ParameterThreshold
from readings.models import Parameter, Reading
from readings.tests import ReadingsTestCase
from stations.models import STP, Site, State


class DashboardTestCase(ReadingsTestCase):
    """
    Kanpur: 10 MLD, NGP, with an inlet and an outlet.
    Pune: 50 MLD, Non-NGP, closed, with an inlet only.
    """

    URL = "/"
    MARCH = {"from_date": "2026-03-01", "to_date": "2026-03-31"}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kanpur, cls.pune = cls.site.stp, cls.other_site.stp
        STP.objects.filter(pk=cls.pune.pk).update(
            capacity_mld=50, category="non_ngp", status="closed"
        )
        cls.outlet = Site.objects.create(
            stp=cls.kanpur, name="Kanpur outlet", code="UP-01-OUT", site_type="outlet"
        )
        ParameterThreshold.objects.create(
            parameter=Parameter.objects.get(code="bod"), site_type="outlet", max_value=25
        )
        cls.read(cls.site, 1, 9, bod=200, cod=400)
        cls.read(cls.outlet, 1, 9, bod=30, cod=40)  # Opens an alert.
        cls.read(cls.other_site, 3, 9, bod=100)

    @classmethod
    def read(cls, site, day, hour, **values):
        return Reading.objects.create(
            site=site, reading_at=cls.ist(2026, 3, day, hour), **values
        )

    def setUp(self):
        self.client.force_login(self.viewer)

    def load(self, **query):
        response = self.client.get(self.URL, {**self.MARCH, **query})
        dashboard = response.context["dashboard"]
        self.cards = dashboard["cards"]
        self.charts = {chart["id"]: chart for chart in dashboard["charts"]}
        return response

    def values(self, chart_id):
        """Return {series key: {label: value}} for one chart."""
        chart = self.charts[chart_id]
        return {
            series["key"]: dict(zip(chart["labels"], series["values"]))
            for series in chart["series"]
        }


class CardTests(DashboardTestCase):
    def test_all_cards(self):
        now = timezone.now()
        Site.objects.filter(pk=self.site.pk).update(expected_interval=60)
        Site.objects.filter(pk=self.outlet.pk).update(
            expected_interval=60, last_data_received=now
        )
        Reading.objects.create(site=self.outlet, reading_at=now, ph=7)
        self.load()
        self.assertEqual(
            self.cards,
            {
                "stps": 2,
                "active_stps": 1,
                "sites": 3,
                "online_sites": 1,
                "offline_sites": 1,  # Pune has no schedule, so it is neither.
                "readings": 3,
                "todays_readings": 1,
                "alerts": 1,
            },
        )

    def test_resolved_alerts_are_not_counted(self):
        self.outlet.readings.get().alerts.get().change_status("resolved", self.admin, "x")
        self.load()
        self.assertEqual(self.cards["alerts"], 0)

    def test_inactive_sites_are_neither_online_nor_offline(self):
        Site.objects.update(is_active=False, expected_interval=60)
        self.load()
        self.assertEqual((self.cards["online_sites"], self.cards["offline_sites"]), (0, 0))
        self.assertEqual(self.values("status")["inactive"], {"Kanpur STP": 2, "Pune STP": 1})


class SensorHealthTests(DashboardTestCase):
    def setUp(self):
        super().setUp()
        # Kanpur's inlet measures pH and is fine. Its outlet has been stuck all day.
        now = timezone.now()
        for hours in range(9, 0, -1):
            at = now - timedelta(hours=hours)
            Reading.objects.create(site=self.site, reading_at=at, ph=7 + hours % 3 / 10)
            Reading.objects.create(site=self.outlet, reading_at=at, ph=7.2)

    def counts(self, **query):
        return self.load(**query).context["sensors"]["counts"]

    def test_counts_match_the_sensor_page(self):
        counts = self.counts(stp=self.kanpur.pk)
        self.assertEqual((counts["attention"], counts["healthy"]), (1, 1))
        page = self.client.get("/sensors/", {"stp": self.kanpur.pk})
        self.assertEqual(page.context["counts"], counts)

    def test_filters(self):
        self.assertEqual(self.counts(site_type="inlet", stp=self.kanpur.pk)["attention"], 0)
        self.assertEqual(self.counts(site_type="outlet")["attention"], 1)
        response = self.load(stp=self.pune.pk)
        self.assertEqual(response.context["sensors"]["counts"]["attention"], 0)
        # The link keeps the STP, but not filters the sensor page does not have.
        response = self.load(stp=self.kanpur.pk, category="ngp")
        self.assertContains(response, f'href="/sensors/?stp={self.kanpur.pk}"')

    def test_operator_only_gets_assigned_stps(self):
        self.kanpur.operators.clear()
        self.pune.operators.add(self.operator)
        self.client.force_login(self.operator)
        self.assertEqual(self.counts()["attention"], 0)

    def test_without_sensors(self):
        Reading.objects.all().delete()
        self.assertContains(self.load(), "No sensors to check yet.")


class ChartTests(DashboardTestCase):
    def test_all_seven_charts_are_there(self):
        self.load()
        self.assertEqual(
            list(self.charts),
            ["status", "states", "bod", "cod", "tss", "efficiency", "daily"],
        )

    def test_comparison_and_efficiency(self):
        self.load()
        self.assertEqual(
            self.values("bod"), {"inlet": {"Kanpur STP": 200}, "outlet": {"Kanpur STP": 30}}
        )
        self.assertEqual(
            self.values("efficiency"),
            {
                "bod_removed": {"Kanpur STP": 85},
                "cod_removed": {"Kanpur STP": 90},
                "tss_removed": {"Kanpur STP": None},
            },
        )
        self.assertEqual(self.charts["tss"]["labels"], [])

    def test_states(self):
        self.load()
        self.assertEqual(sum(self.values("states")["count"].values()), 2)

    def test_daily_chart_includes_days_without_readings(self):
        self.load(to_date="2026-03-04")
        self.assertEqual(self.charts["daily"]["series"][0]["values"], [2, 0, 1, 0])
        self.assertEqual(self.charts["daily"]["labels"][0], "01 Mar 2026")

    def test_daily_chart_uses_indian_days(self):
        self.read(self.site, 2, 0, ph=7)  # Still 1 March in UTC.
        self.load(to_date="2026-03-02")
        self.assertEqual(self.charts["daily"]["series"][0]["values"], [2, 1])


class FilterTests(DashboardTestCase):
    def test_stp_filters_change_cards_and_charts(self):
        for query in [
            {"stp": self.kanpur.pk},
            {"category": "ngp"},
            {"max_capacity": "10"},
        ]:
            with self.subTest(query=query):
                self.load(**query)
                self.assertEqual(
                    (self.cards["stps"], self.cards["sites"], self.cards["readings"]),
                    (1, 2, 2),
                )
                self.assertEqual(self.charts["status"]["labels"], ["Kanpur STP"])
                self.assertEqual(self.charts["daily"]["series"][0]["values"][2], 0)
        self.load(min_capacity="50")
        self.assertEqual(self.charts["status"]["labels"], ["Pune STP"])
        self.assertEqual(self.charts["bod"]["labels"], [])

    def test_state_filter(self):
        state = State.objects.last()
        STP.objects.filter(pk=self.pune.pk).update(state=state)
        self.load(state=state.pk)
        self.assertEqual(self.values("states"), {"count": {state.name: 1}})

    def test_site_type_filter(self):
        response = self.load(site_type="outlet")
        self.assertEqual(
            (self.cards["sites"], self.cards["readings"], self.cards["alerts"]), (1, 1, 1)
        )
        self.assertEqual(self.values("bod"), {"outlet": {"Kanpur STP": 30}})
        self.assertEqual(self.charts["bod"]["title"], "Outlet BOD")
        self.assertContains(response, "Efficiency needs both inlet and outlet.")
        self.load(site_type="inlet")
        self.assertEqual(self.cards["alerts"], 0)

    def test_date_filter(self):
        self.load(from_date="2026-03-03")
        self.assertEqual((self.cards["readings"], self.cards["alerts"]), (1, 0))
        self.assertEqual(self.charts["efficiency"]["labels"], [])

    def test_wrong_filters_show_an_error_and_no_numbers(self):
        for query in [{"from_date": "2026-04-01"}, {"min_capacity": "-1"}]:
            with self.subTest(query=query):
                response = self.client.get(self.URL, {**self.MARCH, **query})
                self.assertTrue(response.context["form"].errors)
                self.assertIsNone(response.context["dashboard"])


class PageTests(DashboardTestCase):
    def test_default_period_is_30_days(self):
        form = self.client.get(self.URL).context["form"]
        self.assertEqual(form.end - form.start, timedelta(days=30))

    def test_operator_sees_only_assigned_stps(self):
        self.client.force_login(self.operator)
        response = self.load()
        self.assertEqual((self.cards["stps"], self.cards["readings"]), (1, 2))
        self.assertNotContains(response, "Pune")

    def test_page_without_stps_explains_what_to_do(self):
        self.kanpur.operators.clear()
        self.client.force_login(self.operator)
        self.assertContains(self.client.get(self.URL), "No STPs are assigned to you yet.")

    def test_names_cannot_inject_html(self):
        STP.objects.filter(pk=self.kanpur.pk).update(name="</script><b>x")
        self.assertNotContains(self.load(), "</script><b>x")

    def test_number_of_queries_does_not_grow_with_stps(self):
        def count_queries():
            with CaptureQueriesContext(connection) as queries:
                self.load()
            return len(queries)

        before = count_queries()
        for number in range(3):
            self.read(self.make_site(f"Extra{number}", f"EX-{number}"), 1, 9, bod=100)
        self.assertEqual(count_queries(), before)
