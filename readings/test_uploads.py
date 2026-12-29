"""Tests for the CSV and Excel upload."""

import csv
import io
import zipfile
from datetime import date, datetime, time
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from core.exports import safe_cell
from core.models import AuditLog

from . import importer
from .models import Parameter, Reading, RefusedDuplicate, UploadHistory
from .tests import ReadingsTestCase

HEADER = "site_code,date,time,ph,bod\n"
GOOD_ROW = "UP-01-IN,2026-02-01,09:30,7.2,180\n"


class UploadTestCase(ReadingsTestCase):
    def upload(self, content, name="readings.csv"):
        """Send a file through the upload page and follow the redirect."""
        if isinstance(content, str):
            content = content.encode()
        return self.client.post(
            reverse("readings:upload_create"),
            {"file": SimpleUploadedFile(name, content)},
            follow=True,
        )

    def upload_excel(self, *rows):
        workbook = Workbook()
        for row in rows:
            workbook.active.append(row)
        output = io.BytesIO()
        workbook.save(output)
        return self.upload(output.getvalue(), "readings.xlsx")

    def assert_rejected(self, response, message):
        """The rows were checked and refused, and nothing was saved."""
        self.assertContains(response, message)
        self.assertEqual(response.context["upload"].status, "rejected")
        self.assertEqual(Reading.objects.count(), 2)  # The two from setUp

    def assert_unreadable(self, response, message):
        """The file as a whole was refused on the upload form."""
        self.assertIn(message, str(response.context["form"].errors))
        self.assertEqual(Reading.objects.count(), 2)
        self.assertEqual(UploadHistory.objects.count(), 0)


class SuccessfulUploadTests(UploadTestCase):
    def test_csv(self):
        response = self.upload(HEADER + GOOD_ROW + "up-01-in,02/02/2026,18:45,,175.456\n")
        self.assertContains(response, "All 2 readings from this file were saved.")

        first, second = Reading.objects.filter(
            site=self.site, reading_at__month=2
        ).order_by("reading_at")
        self.assertEqual(first.reading_at, self.ist(2026, 2, 1, 9, 30))
        self.assertEqual(second.reading_at, self.ist(2026, 2, 2, 18, 45))
        self.assertIsNone(second.ph)
        self.assertEqual(second.bod, Decimal("175.46"))  # Rounded
        self.assertEqual(second.created_by, self.operator)

        self.site.refresh_from_db()
        self.assertEqual(self.site.last_data_received, second.reading_at)
        self.assertEqual(AuditLog.objects.get().changes, {"Readings imported": ["", "2"]})

    def test_excel_with_real_dates_and_with_text(self):
        self.upload_excel(
            ["Site_Code", "Date", "Time", "pH", "BOD"],
            ["UP-01-IN", date(2026, 2, 1), time(9, 30), 7.2, 180],
            ["UP-01-IN", datetime(2026, 2, 2), "10:00", None, 0],
            ["UP-01-IN", "2026-02-03", "10:00", "7.1", "N/A"],
        )
        self.assertEqual(UploadHistory.objects.get().imported_rows, 3)
        self.assertEqual(
            list(
                Reading.objects.filter(site=self.site, reading_at__month=2)
                .order_by("reading_at")
                .values_list("ph", "bod")
            ),
            [(Decimal("7.2"), 180), (None, 0), (Decimal("7.1"), None)],
        )

    def test_empty_lines_are_skipped_and_do_not_shift_row_numbers(self):
        response = self.upload(HEADER + "\n,,,,\n" + GOOD_ROW)
        self.assertEqual(response.context["upload"].total_rows, 1)
        response = self.upload(HEADER + "\n,,,,\n" + "UP-01-IN,bad,09:30,7,1\n")
        self.assertEqual(response.context["upload"].errors[0]["row"], 4)

    def test_sample_file_matches_the_expected_format(self):
        self.site.code = "DEMO-IN"
        self.site.save()
        self.other_site.code = "DEMO-OUT"
        self.other_site.save()
        self.client.force_login(self.admin)
        sample = settings.BASE_DIR / "sample_data" / "sample_readings.csv"
        response = self.upload(sample.read_bytes())
        self.assertContains(response, "All 10 readings")


class RejectedRowTests(UploadTestCase):
    def test_one_bad_row_stops_the_whole_file(self):
        response = self.upload(HEADER + GOOD_ROW + "UP-01-IN,2026-02-02,09:30,15,180\n")
        self.assert_rejected(response, "Nothing from this file was saved")
        upload = response.context["upload"]
        self.assertEqual(
            (upload.total_rows, upload.imported_rows, upload.failed_rows), (2, 0, 1)
        )
        self.assertEqual(upload.errors[0]["row"], 3)
        self.assertEqual(upload.errors[0]["column"], "ph")

    def test_bad_values(self):
        for row, column in [
            ("NOPE,2026-02-01,09:30,7,1", "site_code"),
            (",2026-02-01,09:30,7,1", "site_code"),
            ("UP-01-IN,2026-02-30,09:30,7,1", "date"),
            ("UP-01-IN,02-13-2026,09:30,7,1", "date"),
            ("UP-01-IN,2999-01-01,09:30,7,1", "date"),
            ("UP-01-IN,0001-01-01,00:00,7,1", "date"),
            ("UP-01-IN,2026-02-01,25:00,7,1", "time"),
            ("UP-01-IN,2026-02-01,,7,1", "time"),
            ("UP-01-IN,2026-02-01,09:30,abc,1", "ph"),
            ("UP-01-IN,2026-02-01,09:30,7,-1", "bod"),
            ("UP-01-IN,2026-02-01,09:30,7,inf", "bod"),
            ("UP-01-IN,2026-02-01,09:30,7,1e999999", "bod"),
            ("UP-01-IN,2026-02-01,09:30,7,123456789012", "bod"),
            ("UP-01-IN,2026-02-01,09:30,,", ""),
        ]:
            with self.subTest(row=row):
                response = self.upload(HEADER + row)
                self.assert_rejected(response, "Problems found")
                columns = [e["column"] for e in response.context["upload"].errors]
                self.assertEqual(columns, [column])

    def test_duplicate_inside_the_file(self):
        self.assert_rejected(
            self.upload(HEADER + GOOD_ROW + GOOD_ROW), "Same site and time as row 2."
        )

    def test_duplicate_of_a_saved_reading(self):
        response = self.upload(HEADER + "UP-01-IN,2026-01-10,09:30:20,7,1\n")
        self.assert_rejected(response, "already saved")
        self.assertEqual(
            RefusedDuplicate.objects.get().reading_at, self.reading.reading_at
        )

    def test_only_duplicate_rows_are_counted_as_duplicates(self):
        self.upload(HEADER + GOOD_ROW + GOOD_ROW + "UP-01-IN,2026-02-02,09:30,99,1\n")
        self.assertEqual(RefusedDuplicate.objects.count(), 1)
        self.upload(HEADER + GOOD_ROW)
        self.assertEqual(RefusedDuplicate.objects.count(), 1)

    def test_inactive_site(self):
        self.site.is_active = False
        self.site.save()
        self.assert_rejected(self.upload(HEADER + GOOD_ROW), "This site is not active.")

    def test_failure_while_saving_leaves_nothing_behind(self):
        with mock.patch.object(
            importer, "update_last_data_received", side_effect=IntegrityError
        ):
            self.assert_unreadable(self.upload(HEADER + GOOD_ROW), "Someone else")


class UnreadableFileTests(UploadTestCase):
    def test_header_problems(self):
        for header, message in [
            ("site_code,date,ph", "Missing columns: time"),
            ("site_code,date,time,ph,colour", "Unknown columns: colour"),
            ("site_code,date,time,ph,pH", "more than once"),
            ("site_code,date,time", "at least one parameter"),
        ]:
            with self.subTest(header=header):
                self.assert_unreadable(self.upload(f"{header}\n1,2,3\n"), message)

    def test_broken_files(self):
        for name, content, message in [
            ("a.csv", HEADER, "no data"),
            ("a.csv", "\n", "not a valid CSV"),
            ("a.csv", HEADER.encode() + b"\xff\xfe,1,2,3,4\n", "CSV UTF-8"),
            ("a.csv", HEADER + GOOD_ROW.strip() + ",9\n", "more values than"),
            ("a.xlsx", "this is not Excel", "damaged"),
            ("a.txt", HEADER + GOOD_ROW, "not allowed"),
        ]:
            with self.subTest(name=name, message=message):
                self.assert_unreadable(self.upload(content, name), message)

    def test_size_limits(self):
        with mock.patch.object(importer, "MAX_ROWS", 1):
            response = self.upload(HEADER + GOOD_ROW + GOOD_ROW)
        self.assert_unreadable(response, "more than 1 rows")
        with mock.patch("readings.forms.MAX_FILE_SIZE", 10):
            self.assert_unreadable(self.upload(HEADER + GOOD_ROW), "larger than 5 MB")

    def test_excel_file_that_unpacks_to_a_huge_size(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("big.xml", "0" * 2000)
        with mock.patch.object(importer, "MAX_UNZIPPED_SIZE", 1000):
            response = self.upload(output.getvalue(), "a.xlsx")
        self.assert_unreadable(response, "too large when unpacked")


class UploadPageTests(UploadTestCase):
    def test_viewer_has_no_access(self):
        self.client.force_login(self.viewer)
        for url in [
            reverse("readings:upload_list"),
            reverse("readings:upload_create"),
            reverse("readings:upload_template", args=["csv"]),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.upload(HEADER + GOOD_ROW).status_code, 403)

    def test_operator_cannot_upload_for_another_stp(self):
        response = self.upload(HEADER + "MH-01-IN,2026-02-01,09:30,7,1\n")
        self.assert_rejected(response, "not assigned to you")

    def test_operator_sees_only_own_uploads(self):
        self.client.force_login(self.admin)
        self.upload(HEADER + "NOPE,2026-02-01,09:30,7,1\n")
        upload = UploadHistory.objects.get()
        urls = [
            reverse(f"readings:{name}", args=[upload.pk])
            for name in ["upload_detail", "upload_errors"]
        ]
        for person, status, count in [(self.admin, 200, 1), (self.operator, 404, 0)]:
            self.client.force_login(person)
            for url in urls:
                with self.subTest(user=person.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, status)
            uploads = self.client.get(reverse("readings:upload_list")).context["uploads"]
            self.assertEqual(len(uploads), count)

    def test_error_report(self):
        upload = self.upload(HEADER + "=1+1,2026-02-01,09:30,7,-5\n").context["upload"]
        response = self.client.get(reverse("readings:upload_errors", args=[upload.pk]))
        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(rows[0], ["Row", "Column", "Value", "Problem"])
        self.assertEqual([row[0] for row in rows[1:]], ["2", "2"])
        # The formula is made harmless, the negative number is unchanged.
        self.assertEqual([row[2] for row in rows[1:]], ["'=1+1", "-5"])

    def test_safe_cell(self):
        for value, expected in [("=A1", "'=A1"), ("-5.2", "-5.2"), ("@x", "'@x"), (3, "3")]:
            with self.subTest(value=value):
                self.assertEqual(safe_cell(value), expected)

    def test_templates(self):
        response = self.client.get(reverse("readings:upload_template", args=["csv"]))
        self.assertEqual(
            response.content.decode("utf-8-sig").strip(), ",".join(importer.ALL_COLUMNS)
        )
        response = self.client.get(reverse("readings:upload_template", args=["xlsx"]))
        workbook = load_workbook(io.BytesIO(response.content))
        self.assertEqual(
            [cell.value for cell in workbook["Readings"][1]], importer.ALL_COLUMNS
        )
        codes = [cell.value for cell in workbook["Site codes"]["A"]]
        self.assertEqual(codes, ["site_code", "UP-01-IN"])  # Not the other STP's
        response = self.client.get(reverse("readings:upload_template", args=["pdf"]))
        self.assertEqual(response.status_code, 404)

    def test_page_shows_current_units(self):
        self.client.get(reverse("readings:upload_create"))
        Parameter.objects.filter(code="totalizer").update(unit="KL")
        response = self.client.get(reverse("readings:upload_create"))
        self.assertContains(response, "Totalizer (KL)")
