from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.models import AuditLog
from readings.models import Parameter, Reading
from readings.tests import ReadingsTestCase
from stations.models import Site

from .models import Alert, ParameterThreshold

# The limits in these tests are made-up numbers, not real standards.


class AlertsTestCase(ReadingsTestCase):
    """
    From ReadingsTestCase: the operator is assigned to "site" (Kanpur inlet)
    but not to "other_site" (Pune inlet). BOD at inlets may be at most 200.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.bod = Parameter.objects.get(code="bod")
        cls.limit = cls.make_limit(max_value=200)

    @classmethod
    def make_limit(cls, code="bod", site_type="inlet", **values):
        return ParameterThreshold.objects.create(
            parameter=Parameter.objects.get(code=code), site_type=site_type, **values
        )

    def make_reading(self, day=1, site=None, **values):
        return Reading.objects.create(
            site=site or self.site, reading_at=self.ist(2026, 3, day, 9, 0), **values
        )

    def make_alert(self, **values):
        return self.make_reading(bod=250, **values).alerts.get()

    def update(self, alert, status, note=""):
        return self.client.post(
            alert.get_absolute_url(), {"status": status, "note": note}, follow=True
        )


class AlertGenerationTests(AlertsTestCase):
    def test_value_above_the_limit_opens_an_alert(self):
        alert = self.make_alert()
        self.assertEqual(alert.status, "open")
        self.assertEqual(alert.observed, "250")
        self.assertEqual(alert.allowed_range, "at most 200")
        event = alert.events.get()
        self.assertTrue(event.is_automatic)

    def test_values_on_or_within_the_limit_are_fine(self):
        self.make_limit("ph", min_value="6.5", max_value="9")
        for day, values in enumerate(
            [{"bod": 200}, {"bod": 0}, {"ph": "6.5"}, {"ph": 9}, {"cod": 9999}], start=1
        ):
            with self.subTest(values=values):
                self.assertFalse(self.make_reading(day, **values).alerts.exists())

    def test_range_with_both_ends(self):
        self.make_limit("ph", min_value="6.5", max_value="9")
        for day, ph in [(1, "6.4"), (2, "9.1")]:
            alert = self.make_reading(day, ph=ph).alerts.get()
            self.assertEqual(alert.allowed_range, "6.5 to 9")

    def test_one_alert_for_each_parameter(self):
        self.make_limit("cod", max_value=100)
        reading = self.make_reading(bod=250, cod=300)
        self.assertEqual(reading.alerts.count(), 2)

    def test_limit_for_another_site_type_is_ignored(self):
        self.make_limit("cod", site_type="outlet", max_value=1)
        self.assertFalse(self.make_reading(cod=300).alerts.exists())

    def test_limit_for_one_stp_replaces_the_general_limit(self):
        own = self.make_limit(stp=self.site.stp, max_value=300)
        self.assertFalse(self.make_reading(1, bod=250).alerts.exists())
        self.assertTrue(self.make_reading(1, self.other_site, bod=250).alerts.exists())
        # Switched off, so the general limit applies again.
        own.is_active = False
        own.save()
        self.assertTrue(self.make_reading(2, bod=250).alerts.exists())

    def test_adding_a_reading_on_the_website_shows_the_alert(self):
        response = self.client.post(
            reverse("readings:reading_create"), self.data(bod="250"), follow=True
        )
        self.assertContains(response, "BOD was 250, allowed at most 200.")

    def test_upload_opens_alerts(self):
        content = (
            "site_code,date,time,bod\n"
            "UP-01-IN,2026-02-01,09:30,250\n"
            "UP-01-IN,2026-02-02,09:30,100\n"
        )
        response = self.client.post(
            reverse("readings:upload_create"),
            {"file": SimpleUploadedFile("a.csv", content.encode())},
            follow=True,
        )
        self.assertContains(response, "opened new alerts: 1.")
        alert = Alert.objects.get()
        self.assertEqual(alert.observed_value, 250)
        self.assertEqual(alert.events.count(), 1)

    def test_rejected_upload_opens_no_alerts(self):
        content = "site_code,date,time,bod\nUP-01-IN,2026-02-01,09:30,250\nX,,,\n"
        self.client.post(
            reverse("readings:upload_create"),
            {"file": SimpleUploadedFile("a.csv", content.encode())},
        )
        self.assertEqual(Alert.objects.count(), 0)


class EditedReadingTests(AlertsTestCase):
    def edit(self, alert, **values):
        reading = Reading.objects.get(pk=alert.reading_id)
        for name, value in values.items():
            setattr(reading, name, value)
        reading.save()
        alert.refresh_from_db()

    def test_corrected_value_resolves_the_alert(self):
        alert = self.make_alert()
        self.edit(alert, bod=150)
        self.assertEqual(alert.status, "resolved")
        self.assertEqual(alert.observed_value, 250)  # History is kept.

    def test_same_wrong_value_entered_again_reopens_the_alert(self):
        alert = self.make_alert()
        self.edit(alert, bod=150)
        self.edit(alert, bod=250)
        self.assertEqual(alert.status, "open")

    def test_new_value_still_outside_the_limit_reopens_the_alert(self):
        alert = self.make_alert()
        alert.change_status("resolved", self.operator, "Checked")
        self.edit(alert, bod=300)
        self.assertEqual((alert.status, alert.observed), ("open", "300"))
        self.assertIn("from 250 to 300", alert.events.last().note)

    def test_editing_another_value_leaves_a_resolved_alert_alone(self):
        alert = self.make_alert()
        alert.change_status("resolved", self.operator, "Checked")
        self.edit(alert, ph=7)
        self.assertEqual(alert.status, "resolved")
        self.assertEqual(alert.events.count(), 2)

    def test_changing_or_deleting_a_limit_keeps_existing_alerts(self):
        alert = self.make_alert()
        self.limit.max_value = 500
        self.limit.save()
        self.limit.delete()
        alert.refresh_from_db()
        self.assertEqual((alert.status, alert.allowed_range), ("open", "at most 200"))


class AlertPageTests(AlertsTestCase):
    def test_acknowledge_then_resolve(self):
        alert = self.make_alert()
        self.update(alert, "acknowledged")
        response = self.update(alert, "resolved", "Blower repaired")
        self.assertContains(response, "The alert is now resolved.")
        self.assertContains(response, "Blower repaired")
        self.assertEqual(
            list(alert.events.values_list("status", "user__username")),
            [("open", None), ("acknowledged", "operator"), ("resolved", "operator")],
        )

    def test_resolving_needs_a_note(self):
        alert = self.make_alert()
        self.assertContains(self.update(alert, "resolved", "  "), "Please say what was")
        alert.refresh_from_db()
        self.assertEqual(alert.status, "open")

    def test_status_cannot_go_backwards(self):
        alert = self.make_alert()
        alert.change_status("acknowledged", self.operator)
        self.assertIn("status", self.update(alert, "open").context["form"].errors)
        alert.change_status("resolved", self.operator, "Done")
        self.assertContains(self.update(alert, "acknowledged"), "already resolved")
        alert.refresh_from_db()
        self.assertEqual(alert.status, "resolved")

    def test_filters(self):
        first = self.make_alert(day=1)
        second = self.make_alert(day=5, site=self.other_site)
        second.change_status("resolved", self.admin, "Done")
        self.client.force_login(self.viewer)
        for query, expected in [
            ({}, [second, first]),
            ({"status": "open"}, [first]),
            ({"q": "pune"}, [second]),
            ({"stp": self.site.stp_id}, [first]),
            ({"parameter": self.bod.pk}, [second, first]),
            ({"site_type": "outlet"}, []),
            ({"from_date": "2026-03-05"}, [second]),
            ({"to_date": "2026-03-01"}, [first]),
        ]:
            with self.subTest(query=query):
                response = self.client.get(reverse("alerts:alert_list"), query)
                self.assertQuerySetEqual(response.context["alerts"], expected)

    def test_operator_sees_only_assigned_stps(self):
        own, other = self.make_alert(), self.make_alert(site=self.other_site)
        response = self.client.get(reverse("alerts:alert_list"))
        self.assertQuerySetEqual(response.context["alerts"], [own])
        self.assertEqual(self.client.get(other.get_absolute_url()).status_code, 404)
        self.assertEqual(self.update(other, "acknowledged").status_code, 404)

    def test_viewer_is_read_only(self):
        alert = self.make_alert()
        self.client.force_login(self.viewer)
        response = self.client.get(alert.get_absolute_url())
        self.assertNotContains(response, "Update this alert")
        self.assertEqual(self.update(alert, "acknowledged").status_code, 403)


class LimitTests(AlertsTestCase):
    def setUp(self):
        self.client.force_login(self.admin)

    def limit_data(self, **changes):
        return {
            "parameter": self.bod.pk,
            "site_type": "outlet",
            "max_value": "30",
            "is_active": "on",
            **changes,
        }

    def test_project_has_no_built_in_limits(self):
        self.assertQuerySetEqual(ParameterThreshold.objects.all(), [self.limit])

    def test_add_edit_and_delete_are_logged(self):
        self.client.post(reverse("alerts:threshold_create"), self.limit_data())
        limit = ParameterThreshold.objects.get(site_type="outlet")
        self.client.post(
            reverse("alerts:threshold_update", args=[limit.pk]),
            self.limit_data(max_value="20"),
        )
        self.client.post(reverse("alerts:threshold_delete", args=[limit.pk]))
        self.assertFalse(ParameterThreshold.objects.filter(pk=limit.pk).exists())
        deleted, updated, created = AuditLog.objects.all()
        self.assertEqual(
            updated.changes, {"Highest allowed value": ["30.000", "20.000"]}
        )
        self.assertEqual(deleted.object_label, "BOD, Outlet, all STPs")

    def test_invalid_limits(self):
        for changes in [{"max_value": ""}, {"min_value": "40"}, {"max_value": "-1"}]:
            with self.subTest(changes=changes):
                response = self.client.post(
                    reverse("alerts:threshold_create"), self.limit_data(**changes)
                )
                self.assertTrue(response.context["form"].errors)

    def test_duplicate_limits_are_rejected(self):
        response = self.client.post(
            reverse("alerts:threshold_create"), self.limit_data(site_type="inlet")
        )
        self.assertContains(response, "A limit for all STPs already exists")
        self.make_limit(stp=self.site.stp, max_value=1)
        with self.assertRaisesMessage(ValidationError, "already has a limit"):
            ParameterThreshold(
                parameter=self.bod, site_type="inlet", stp=self.site.stp, max_value=2
            ).full_clean()

    def test_only_super_admins_can_change_limits(self):
        urls = [
            reverse("alerts:threshold_create"),
            reverse("alerts:threshold_update", args=[self.limit.pk]),
            reverse("alerts:threshold_delete", args=[self.limit.pk]),
            reverse("alerts:threshold_check"),
        ]
        for person in [self.operator, self.viewer]:
            self.client.force_login(person)
            self.assertEqual(
                self.client.get(reverse("alerts:threshold_list")).status_code, 200
            )
            for url in urls:
                with self.subTest(user=person.username, url=url):
                    self.assertEqual(self.client.post(url).status_code, 403)

    def test_operator_sees_general_limits_and_those_of_own_stps(self):
        own = self.make_limit(stp=self.site.stp, max_value=1)
        self.make_limit(stp=self.other_site.stp, max_value=1)
        self.client.force_login(self.operator)
        response = self.client.get(reverse("alerts:threshold_list"))
        self.assertCountEqual(response.context["thresholds"], [self.limit, own])

    def test_check_saved_readings(self):
        # Saved while no COD limit existed. The value is 300.
        self.make_limit("cod", max_value=100)
        existing = self.make_alert()
        existing.change_status("resolved", self.admin, "Done")
        url = reverse("alerts:threshold_check")
        self.assertContains(self.client.post(url, follow=True), "New alerts opened: 1.")
        self.assertContains(self.client.post(url, follow=True), "New alerts opened: 0.")
        alert = Alert.objects.get(parameter__code="cod")
        self.assertEqual(alert.reading, self.other_reading)
        self.assertEqual(alert.observed_value, Decimal(300))
        existing.refresh_from_db()
        self.assertEqual(existing.status, "resolved")

    def test_deleting_a_reading_deletes_its_alerts(self):
        alert = self.make_alert()
        self.client.post(reverse("readings:reading_delete", args=[alert.reading_id]))
        self.assertEqual(Alert.objects.count(), 0)
        self.assertEqual(Site.objects.count(), 2)
