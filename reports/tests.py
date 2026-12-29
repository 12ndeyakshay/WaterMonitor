import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch

from django.urls import reverse
from openpyxl import load_workbook

from alerts.models import ParameterThreshold
from readings.models import Parameter, Reading, RefusedDuplicate
from readings.tests import ReadingsTestCase
from stations.models import STP, Site, State

from .builders import REPORT_TYPES


class ReportsTestCase(ReadingsTestCase):
    """
    Kanpur has an inlet and an outlet with readings on 1 and 2 March 2026.
    Pune has one inlet reading on 1 March.
    """

    MARCH = {"from_date": "2026-03-01", "to_date": "2026-03-31"}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kanpur, cls.pune = cls.site.stp, cls.other_site.stp
        cls.outlet = Site.objects.create(
            stp=cls.kanpur, name="Kanpur outlet", code="UP-01-OUT", site_type="outlet"
        )
        cls.bod = Parameter.objects.get(code="bod")
        ParameterThreshold.objects.create(
            parameter=cls.bod, site_type="outlet", max_value=25
        )
        cls.read(cls.site, 1, 9, bod=200, totalizer=100)
        cls.read(cls.site, 1, 15, bod=100, totalizer=150)
        cls.read(cls.outlet, 1, 9, bod=30)  # Outside the limit.
        cls.read(cls.outlet, 2, 9, bod=10, cod=40)
        cls.read(cls.other_site, 1, 9, cod=300)

    @classmethod
    def read(cls, site, day, hour, **values):
        return Reading.objects.create(
            site=site, reading_at=cls.ist(2026, 3, day, hour), **values
        )

    def setUp(self):
        self.client.force_login(self.viewer)

    def page(self, slug, **query):
        return self.client.get(
            reverse("reports:report", args=[slug]), {**self.MARCH, **query}
        )

    def export(self, slug, file_type, **query):
        return self.client.get(
            reverse("reports:export", args=[slug, file_type]), {**self.MARCH, **query}
        )

    def rows(self, slug, **query):
        """Return the rows as dictionaries: {column name: value}."""
        report = self.page(slug, **query).context["report"]
        names = [column.name for column in report.columns]
        return [dict(zip(names, row, strict=True)) for row in report.rows]

    def summary(self, slug, **query):
        return dict(self.page(slug, **query).context["report"].summary)


class ReportContentTests(ReportsTestCase):
    def test_daily(self):
        rows = self.rows("daily", stp=self.kanpur.pk)
        self.assertEqual(
            [(row["Day"], row["Site type"], row["Readings"]) for row in rows],
            [
                (date(2026, 3, 1), "Inlet", 2),
                (date(2026, 3, 1), "Outlet", 1),
                (date(2026, 3, 2), "Outlet", 1),
            ],
        )
        self.assertEqual(rows[0]["BOD (mg/L)"], 150)
        self.assertIsNone(rows[0]["COD (mg/L)"])

    def test_totalizer_shows_the_highest_value(self):
        row = self.rows("daily", site=self.site.pk)[0]
        self.assertEqual(row["Totalizer (m³)"], 150)

    def test_days_follow_indian_time(self):
        self.read(self.site, 2, 0, ph=7)  # Still 1 March in UTC.
        days = [row["Day"] for row in self.rows("daily", site=self.site.pk)]
        self.assertEqual(days, [date(2026, 3, 1), date(2026, 3, 2)])

    def test_monthly(self):
        rows = self.rows("monthly", stp=self.kanpur.pk, from_date="2026-01-01")
        self.assertEqual(
            [(row["Month"], row["Site type"], row["Readings"]) for row in rows],
            [("Jan 2026", "Inlet", 1), ("Mar 2026", "Inlet", 2), ("Mar 2026", "Outlet", 2)],
        )

    def test_states(self):
        STP.objects.filter(pk=self.pune.pk).update(
            state=State.objects.last(), status="closed", capacity_mld=50
        )
        Site.objects.filter(pk=self.site.pk).update(
            expected_interval=1440, installation_date=date(2026, 1, 1)
        )
        first, last = self.rows("state-wise")
        self.assertEqual(first["State"], State.objects.first().name)
        self.assertEqual(
            [first[name] for name in ["STPs", "Sites", "Readings", "Values outside limits"]],
            [1, 2, 4, 1],
        )
        self.assertEqual(first["Average efficiency (%)"], Decimal("85.0"))
        self.assertEqual(first["Data availability (%)"], round(1 / 31 * 100, 1))
        self.assertEqual((last["Operational STPs"], last["Capacity (MLD)"]), (0, 50))
        self.assertIsNone(last["Average efficiency (%)"])

    def test_inlet_outlet(self):
        row = self.rows("inlet-outlet", parameter=self.bod.pk)[0]
        self.assertEqual(
            list(row.values()),
            [str(self.kanpur), "BOD (mg/L)", 2, 150, 2, 20, -130],
        )

    def test_water_quality(self):
        self.assertEqual(len(self.rows("water-quality")), 5)
        rows = self.rows("water-quality", parameter=self.bod.pk)
        self.assertEqual([row["BOD (mg/L)"] for row in rows], [200, 30, 100, 10])
        self.assertNotIn("COD (mg/L)", rows[0])

    def test_efficiency_only_uses_matched_readings(self):
        rows = self.rows("efficiency")
        self.assertEqual(
            [list(row.values())[2:] for row in rows],
            [["BOD (mg/L)", 1, 200, 30, Decimal("85.0")]],
        )

    def test_exceedance(self):
        [row] = self.rows("exceedance")
        self.assertEqual(
            (row["Observed value"], row["Allowed range"], row["Alert status"]),
            (30, "at most 25", "Open"),
        )
        self.assertEqual(self.summary("exceedance")["Open"], 1)

    def test_corrected_reading_is_not_an_exceedance(self):
        reading = self.outlet.readings.get(bod=30)
        reading.bod = 20
        reading.save()
        self.assertEqual(self.rows("exceedance"), [])

    def test_availability(self):
        Site.objects.filter(pk=self.site.pk).update(
            expected_interval=1440, installation_date=date(2026, 1, 1)
        )
        rows = {
            (row["STP"], row["Site type"]): row
            for row in self.rows("availability", to_date="2026-03-04")
        }
        inlet = rows[str(self.kanpur), "Inlet"]
        self.assertEqual(
            [inlet[name] for name in ["Expected", "Received", "Missing", "Availability (%)"]],
            [4, 1, 3, 25],
        )
        self.assertIn("Offline, last reading", inlet["Status now"])
        self.assertIsNone(rows[str(self.pune), "Inlet"]["Expected"])


    def test_availability_counts_refused_duplicates(self):
        for day in (1, 2, 40):  # The last one is outside the chosen dates.
            RefusedDuplicate.objects.create(
                site=self.site, reading_at=self.ist(2026, 3, 1) + timedelta(days=day - 1)
            )
        rows = {
            (row["STP"], row["Site type"]): row["Duplicates refused"]
            for row in self.rows("availability")
        }
        self.assertEqual(rows[str(self.kanpur), "Inlet"], 2)
        self.assertEqual(rows[str(self.kanpur), "Outlet"], 0)
        self.assertEqual(self.summary("availability")["Duplicates refused"], 2)
        self.assertEqual(self.summary("data-quality")["Duplicates refused"], 2)


class DataQualityTests(ReportsTestCase):
    """Pune's inlet sends pH every hour on 10 March: stuck for 9 hours, then a jump."""

    DAY = {"from_date": "2026-03-10", "to_date": "2026-03-10"}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Site.objects.filter(pk=cls.other_site.pk).update(
            expected_interval=60, installation_date=date(2026, 1, 1)
        )
        for hour, value in enumerate([7.2] * 10 + [12, 7.1]):
            cls.read(cls.other_site, 10, hour, ph=value)

    def test_one_sensor(self):
        [row] = self.rows("data-quality", stp=self.pune.pk, parameter=self.ph().pk, **self.DAY)
        self.assertEqual(
            list(row.values())[:-1],
            # 24 hours expected, 12 received, and only the last one looks normal.
            [str(self.pune), "Inlet", "pH", 4, "Needs attention", "Silent",
             24, 12, 12, 9.0, 1],
        )
        self.assertEqual(row["Last value (IST)"], self.ist(2026, 3, 10, 11))

    def test_summary_and_order(self):
        # Kanpur has no interval, so its few good readings give a full score.
        slug, dates = "data-quality", {"to_date": "2026-03-10"}
        names = [row["Status"] for row in self.rows(slug, **dates)]
        self.assertEqual(names[0], "Needs attention")
        self.assertEqual(names[-1], "Healthy")
        summary = self.summary(slug, **dates)
        self.assertEqual(summary["Sensors"], len(names))
        self.assertEqual(summary["Needs attention"], names.count("Needs attention"))

    def test_nothing_to_check(self):
        summary = self.summary("data-quality", from_date="2020-01-01", to_date="2020-01-02")
        self.assertEqual(summary["Sensors"], 0)
        self.assertIsNone(summary["Average score"])

    def test_at_most_31_days(self):
        response = self.page("data-quality", from_date="2026-02-01")
        self.assertContains(response, "Choose at most 31 days.")
        self.assertNotContains(self.page("daily", from_date="2026-02-01"), "Choose at most")

    @staticmethod
    def ph():
        return Parameter.objects.get(code="ph")


class FilterTests(ReportsTestCase):
    def test_date_and_state_filters(self):
        self.assertEqual(len(self.rows("water-quality", from_date="2026-03-02")), 1)
        state = State.objects.last()
        STP.objects.filter(pk=self.pune.pk).update(state=state)
        self.assertEqual(len(self.rows("water-quality", state=state.pk)), 1)

    def test_each_report_only_offers_filters_it_uses(self):
        for slug, report_type in REPORT_TYPES.items():
            with self.subTest(slug=slug):
                fields = set(self.page(slug).context["form"].fields)
                self.assertEqual(
                    fields - {"from_date", "to_date", "state", "stp"},
                    set(report_type.extra_filters),
                )

    def test_site_of_another_stp_is_an_error(self):
        response = self.page("daily", stp=self.pune.pk, site=self.site.pk)
        self.assertContains(response, "This site belongs to another STP.")
        self.assertNotIn("report", response.context)

    def test_wrong_filters_are_not_exported(self):
        response = self.export("daily", "csv", from_date="2026-04-01")
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(response.url), "must not be after the end date")

    def test_too_many_rows(self):
        with patch("reports.builders.MAX_ROWS", 2):
            for slug in ["daily", "water-quality"]:
                with self.subTest(slug=slug):
                    self.assertContains(self.page(slug), "Choose fewer days or one STP.")
                    self.assertEqual(self.export(slug, "csv").status_code, 302)


class ExportTests(ReportsTestCase):
    def test_every_report_in_every_format(self):
        first_bytes_of = {"xlsx": b"PK", "csv": b"\xef\xbb\xbf", "pdf": b"%PDF"}
        for slug in REPORT_TYPES:
            for file_type, first_bytes in first_bytes_of.items():
                # The second round has no data at all.
                for dates in [{}, {"from_date": "2020-01-01", "to_date": "2020-01-02"}]:
                    with self.subTest(slug=slug, file_type=file_type, dates=dates):
                        response = self.export(slug, file_type, **dates)
                        self.assertEqual(response.status_code, 200)
                        self.assertTrue(response.content.startswith(first_bytes))
                        self.assertIn(
                            f"{slug}-report_20", response["Content-Disposition"]
                        )

    def test_csv_content(self):
        response = self.export("water-quality", "csv", stp=self.kanpur.pk)
        lines = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(lines[0], ["WaterMonitor"])
        self.assertIn(["Report", "Water Quality Report"], lines)
        self.assertIn(["Period", "01 Mar 2026 to 31 Mar 2026"], lines)
        self.assertIn(["Filters", f"STP: {self.kanpur}"], lines)
        self.assertIn(["Total readings", "4"], lines)
        self.assertEqual(lines[-4][:3], ["2026-03-01 09:00", str(self.kanpur), "Inlet"])

    def test_excel_keeps_real_numbers_and_dates(self):
        response = self.export("water-quality", "xlsx", parameter=self.bod.pk)
        sheet = load_workbook(BytesIO(response.content)).active
        rows = list(sheet.iter_rows(values_only=True))
        self.assertEqual(rows[0][0], "WaterMonitor")
        self.assertEqual(
            rows[-1], (datetime(2026, 3, 2, 9), str(self.kanpur), "Outlet", 10)
        )

    def test_names_cannot_become_formulas_or_break_the_pdf(self):
        name = '=HYPERLINK("x") <b>&</i>'
        STP.objects.filter(pk=self.kanpur.pk).update(name=name)
        self.assertEqual(self.export("water-quality", "pdf").status_code, 200)
        self.assertContains(self.export("water-quality", "csv"), "'=HYPERLINK")
        excel = self.export("water-quality", "xlsx")
        cells = [
            cell
            for row in load_workbook(BytesIO(excel.content)).active
            for cell in row
            if "HYPERLINK" in str(cell.value)
        ]
        self.assertTrue(cells)
        self.assertEqual({cell.data_type for cell in cells}, {"s"})  # Text
        self.assertNotContains(self.page("water-quality"), "<b>&</i>")

    def test_long_pdf_is_refused_with_a_message(self):
        with patch("reports.views.MAX_PDF_ROWS", 2):
            self.assertNotContains(self.page("water-quality"), "export/pdf")
            response = self.client.get(self.export("water-quality", "pdf").url)
            self.assertContains(response, "A PDF can hold 2 rows.")

    def test_export_uses_the_dates_shown_on_the_page(self):
        response = self.client.get(reverse("reports:report", args=["daily"]))
        self.assertRegex(response.context["export_query"], r"from_date=20\d\d-")


class PermissionTests(ReportsTestCase):
    def test_every_role_can_view_and_export(self):
        for user in [self.admin, self.operator, self.viewer]:
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertContains(self.client.get(reverse("reports:report_list")), "Daily STP")
                self.assertEqual(self.export("daily", "csv").status_code, 200)

    def test_operator_only_gets_assigned_stps(self):
        self.client.force_login(self.operator)
        for slug in REPORT_TYPES:
            with self.subTest(slug=slug):
                self.assertNotContains(self.page(slug), "Pune")
                self.assertNotContains(self.export(slug, "csv"), "Pune")
        self.assertEqual(self.rows("state-wise")[0]["STPs"], 1)
        response = self.page("daily", stp=self.pune.pk)
        self.assertTrue(response.context["form"].errors)

    def test_login_is_required(self):
        self.client.logout()
        for response in [self.page("daily"), self.export("daily", "csv")]:
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response.url)

    def test_unknown_report_or_format(self):
        self.assertEqual(self.page("nothing").status_code, 404)
        self.assertEqual(self.export("daily", "exe").status_code, 404)
