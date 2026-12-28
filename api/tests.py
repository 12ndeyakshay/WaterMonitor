from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from alerts.models import ParameterThreshold
from readings.models import Parameter, Reading
from readings.tests import ReadingsTestCase
from stations.models import STP, Site

PASSWORD = "Test-only-pass-4821"
LISTS = ["stp_list", "site_list", "reading_list", "alert_list", "efficiency"]


class APITestCase(ReadingsTestCase):
    """Kanpur has an inlet and an outlet; Pune has an inlet. See ReadingsTestCase."""

    MARCH = {"from_date": "2026-03-01", "to_date": "2026-03-31"}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kanpur, cls.pune = cls.site.stp, cls.other_site.stp
        cls.outlet = Site.objects.create(
            stp=cls.kanpur, name="Kanpur outlet", code="UP-01-OUT", site_type="outlet"
        )
        for site_type, limit in [("outlet", 25), ("inlet", 250)]:
            ParameterThreshold.objects.create(
                parameter=Parameter.objects.get(code="bod"),
                site_type=site_type,
                max_value=limit,
            )
        cls.read(cls.site, bod=200)
        cls.read(cls.outlet, bod=30)  # Opens an alert.
        cls.read(cls.other_site, bod=300)  # Opens an alert.

    @classmethod
    def read(cls, site, day=1, **values):
        return Reading.objects.create(
            site=site, reading_at=cls.ist(2026, 3, day, 9), **values
        )

    def setUp(self):
        cache.clear()  # Forget the login attempts counted in other tests.
        self.client = APIClient()
        self.client.force_authenticate(self.viewer)

    def get(self, name, *args, **query):
        return self.client.get(reverse(f"api:{name}", args=args), query)

    def results(self, name, **query):
        response = self.get(name, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]


class ListTests(APITestCase):
    def test_stps(self):
        stp = self.results("stp_list", q="kanpur")[0]
        self.assertEqual(
            (stp["code"], stp["state_name"], stp["capacity_mld"]),
            ("UP-01", self.kanpur.state.name, 10.0),
        )

    def test_stp_detail_includes_sites(self):
        stp = self.get("stp_detail", self.kanpur.pk).json()
        self.assertEqual([site["site_type"] for site in stp["sites"]], ["inlet", "outlet"])

    def test_sites(self):
        Site.objects.filter(pk=self.outlet.pk).update(expected_interval=60)
        Site.objects.filter(pk=self.other_site.pk).update(is_active=False)
        connections = {
            site["code"]: site["connection"] for site in self.results("site_list")
        }
        self.assertEqual(
            connections,
            {"UP-01-IN": "unscheduled", "UP-01-OUT": "offline", "MH-01-IN": "inactive"},
        )
        self.assertEqual(len(self.results("site_list", stp=self.kanpur.pk)), 2)

    def test_readings_use_indian_time_and_real_numbers(self):
        reading = self.results("reading_list", site=self.outlet.pk)[0]
        self.assertEqual(reading["reading_at"], "2026-03-01T09:00:00+05:30")
        self.assertEqual(reading["bod"], 30.0)
        self.assertIsNone(reading["cod"])  # Not measured, so not zero.

    def test_reading_filters(self):
        self.assertEqual(len(self.results("reading_list", **self.MARCH)), 3)
        self.assertEqual(len(self.results("reading_list", site_type="outlet")), 1)
        self.assertEqual(len(self.results("reading_list", parameter="cod")), 1)

    def test_reading_detail(self):
        reading = self.get("reading_detail", self.reading.pk).json()
        self.assertEqual((reading["ph"], reading["stp_name"]), (7.2, "Kanpur STP"))

    def test_alerts(self):
        [alert] = self.results("alert_list", parameter="bod", site_type="outlet")
        self.assertEqual(
            [alert[name] for name in ["observed_value", "min_allowed", "max_allowed", "status"]],
            [30.0, None, 25.0, "open"],
        )
        self.assertEqual(self.results("alert_list", status="resolved"), [])

    def test_wrong_filters_are_explained(self):
        for name, query in [
            ("reading_list", {"from_date": "yesterday"}),
            ("reading_list", {"parameter": "gold"}),
            ("stp_list", {"state": "999999"}),
            ("dashboard", {"from_date": "2026-05-01", "to_date": "2026-04-01"}),
            ("efficiency", {"window": "7"}),
        ]:
            with self.subTest(name=name, query=query):
                response = self.get(name, **query)
                self.assertEqual(response.status_code, 400)
                self.assertIn(next(iter(query)), response.json())

    def test_pages(self):
        first = self.get("reading_list", page_size=2).json()
        second = self.get("reading_list", page_size=2, page=2).json()
        self.assertEqual((first["count"], len(first["results"])), (5, 2))
        self.assertIn("page=2", first["next"])
        ids = {row["id"] for row in first["results"] + second["results"]}
        self.assertEqual(len(ids), 4)
        self.assertEqual(self.get("reading_list", page=99).status_code, 404)

    def test_page_size_has_a_maximum(self):
        times = [self.ist(2026, 2, 1, hour, minute) for hour in range(9) for minute in range(60)]
        Reading.objects.bulk_create(
            Reading(site=self.site, reading_at=time, ph=7) for time in times
        )
        self.assertEqual(len(self.results("reading_list", page_size=100000)), 500)

    def test_number_of_queries_does_not_grow(self):
        def count_queries(name):
            with CaptureQueriesContext(connection) as queries:
                self.results(name, **(self.MARCH if name == "efficiency" else {}))
            return len(queries)

        before = {name: count_queries(name) for name in LISTS}
        for number in range(3):
            self.read(self.make_site(f"Extra{number}", f"EX-{number}"), bod=500)
        self.assertEqual({name: count_queries(name) for name in LISTS}, before)


class ResultTests(APITestCase):
    def test_dashboard(self):
        data = self.get("dashboard", **self.MARCH).json()
        self.assertEqual((data["from_date"], data["to_date"]), ("2026-03-01", "2026-03-31"))
        self.assertEqual(data["statistics"]["readings"], 3)
        self.assertEqual(data["statistics"]["alerts"], 2)
        self.assertEqual(len(data["charts"]), 7)
        data = self.get("dashboard", stp=self.pune.pk, **self.MARCH).json()
        self.assertEqual(data["statistics"]["readings"], 1)

    def test_efficiency(self):
        rows = {row["stp_code"]: row for row in self.results("efficiency", **self.MARCH)}
        self.assertEqual(
            rows["UP-01"]["parameters"][0],
            {
                "parameter": "bod",
                "matched_readings": 1,
                "inlet_average": 200.0,
                "outlet_average": 30.0,
                "reduction_percent": 85.0,
            },
        )
        self.assertIsNone(rows["MH-01"]["average_reduction_percent"])


class PermissionTests(APITestCase):
    def test_login_is_required_everywhere(self):
        self.client.force_authenticate(None)
        for name in [*LISTS, "dashboard", "schema"]:
            with self.subTest(name=name):
                self.assertEqual(self.get(name).status_code, 401)
        self.assertEqual(self.get("stp_detail", self.kanpur.pk).status_code, 401)

    def test_operator_only_receives_assigned_stps(self):
        self.client.force_authenticate(self.operator)
        for name in LISTS:
            with self.subTest(name=name):
                rows = self.results(name, **(self.MARCH if name == "efficiency" else {}))
                self.assertTrue(rows)
                self.assertNotIn("Pune", str(rows))
        self.assertEqual(self.get("stp_detail", self.pune.pk).status_code, 404)
        self.assertEqual(
            self.get("reading_detail", self.other_reading.pk).status_code, 404
        )
        self.assertEqual(self.get("reading_list", stp=self.pune.pk).status_code, 400)
        data = self.get("dashboard", **self.MARCH).json()
        self.assertEqual(data["statistics"]["stps"], 1)

    def test_nothing_can_be_changed(self):
        self.client.force_authenticate(self.admin)
        for name, args in [
            *[(name, []) for name in LISTS],
            ("dashboard", []),
            ("stp_detail", [self.kanpur.pk]),
            ("reading_detail", [self.reading.pk]),
        ]:
            for method in ["post", "put", "patch", "delete"]:
                with self.subTest(name=name, method=method):
                    send = getattr(self.client, method)
                    response = send(reverse(f"api:{name}", args=args), {})
                    self.assertEqual(response.status_code, 405)


class TokenTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(None)
        self.viewer.set_password(PASSWORD)
        self.viewer.save()

    def ask_for_token(self, password=PASSWORD):
        return self.client.post(
            reverse("api:token"), {"username": "viewer", "password": password}
        )

    def use_token(self):
        """Get a token and send it with every following request."""
        token = self.ask_for_token().json()["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

    def test_token_gives_access(self):
        self.use_token()
        self.assertEqual(self.get("stp_list").status_code, 200)

    def test_wrong_password_or_token(self):
        self.assertEqual(self.ask_for_token("wrong").status_code, 400)
        self.client.credentials(HTTP_AUTHORIZATION="Token wrong")
        self.assertEqual(self.get("stp_list").status_code, 401)

    def test_guessing_passwords_is_slowed_down(self):
        codes = [self.ask_for_token("wrong").status_code for _ in range(10)]
        self.assertEqual(set(codes), {400})
        # Pretending to be another visitor does not help.
        self.client.credentials(HTTP_X_FORWARDED_FOR="203.0.113.9")
        self.assertEqual(self.ask_for_token().status_code, 429)

    def test_token_can_be_deleted(self):
        self.use_token()
        self.assertEqual(self.client.delete(reverse("api:token")).status_code, 204)
        self.assertEqual(self.get("stp_list").status_code, 401)

    def test_new_password_ends_the_token(self):
        self.use_token()
        self.viewer.set_password("Another-pass-9932")
        self.viewer.save()
        self.assertEqual(self.get("stp_list").status_code, 401)

    def test_deactivated_user_loses_the_token_for_good(self):
        self.use_token()
        for is_active in [False, True]:
            self.viewer.is_active = is_active
            self.viewer.save()
            self.assertEqual(self.get("stp_list").status_code, 401)

    def test_other_changes_keep_the_token(self):
        self.use_token()
        self.viewer.refresh_from_db()
        self.viewer.first_name = "Asha"
        self.viewer.save()
        self.assertTrue(Token.objects.filter(user=self.viewer).exists())


class DocumentationTests(APITestCase):
    def test_docs_page_needs_a_website_login(self):
        self.client.force_authenticate(None)
        self.assertRedirects(self.get("docs"), f"{reverse('accounts:login')}?next=/api/docs/")
        self.client.force_login(self.viewer)
        self.assertContains(self.get("docs"), "WaterMonitor API")

    def test_schema_lists_every_address(self):
        response = self.get("schema")
        for path in ["stps/{id}", "sites", "readings/{id}", "alerts", "dashboard", "efficiency"]:
            self.assertContains(response, f"/api/v1/{path}/:")

    def test_admin_does_not_show_tokens(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/admin/authtoken/tokenproxy/").status_code, 404)
