from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from core.models import AuditLog

from .models import STP, Site, State


class StationsTestCase(TestCase):
    """One user of each role, and two STPs. The operator is assigned to one."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("admin", role=User.Role.SUPER_ADMIN)
        cls.operator = User.objects.create_user("operator", role=User.Role.OPERATOR)
        cls.viewer = User.objects.create_user("viewer", role=User.Role.VIEWER)
        cls.kanpur = cls.make_stp("Kanpur STP", "UP-01", "Uttar Pradesh", 130)
        cls.pune = cls.make_stp(
            "Pune STP", "MH-01", "Maharashtra", 40, category="non_ngp", status="closed"
        )
        cls.kanpur.operators.add(cls.operator)
        cls.inlet = Site.objects.create(
            stp=cls.kanpur, name="Kanpur inlet", code="UP-01-IN", site_type="inlet"
        )
        cls.pune_site = Site.objects.create(
            stp=cls.pune, name="Pune inlet", code="MH-01-IN", site_type="inlet"
        )

    @staticmethod
    def make_stp(name, code, state, capacity, category="ngp", **extra):
        return STP.objects.create(
            name=name,
            code=code,
            state=State.objects.get(name=state),
            city=name.split()[0],
            capacity_mld=capacity,
            category=category,
            **extra,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def stp_data(self, **changes):
        return {
            "name": "Patna STP",
            "code": "br-01",
            "state": State.objects.get(name="Bihar").pk,
            "city": "Patna",
            "capacity_mld": "60",
            "category": "ngp",
            "status": "operational",
            **changes,
        }

    def site_data(self, **changes):
        return {
            "stp": self.kanpur.pk,
            "site_type": "outlet",
            "name": "Kanpur outlet",
            "code": "UP-01-OUT",
            **changes,
        }


class ModelTests(StationsTestCase):
    def test_states_are_loaded_by_the_migration(self):
        self.assertEqual(State.objects.count(), 36)

    def test_state_in_use_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.kanpur.state.delete()

    def test_database_blocks_a_second_inlet(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Site.objects.create(stp=self.kanpur, name="X", code="X", site_type="inlet")

    def test_code_with_spaces_is_invalid(self):
        self.kanpur.code = "UP 01"
        with self.assertRaises(ValidationError):
            self.kanpur.full_clean()


class STPPageTests(StationsTestCase):
    def test_create_stp(self):
        response = self.client.post(
            reverse("stations:stp_create"), self.stp_data(operators=[self.operator.pk])
        )
        stp = STP.objects.get(code="BR-01")  # Saved in capitals
        self.assertRedirects(response, stp.get_absolute_url())
        self.assertQuerySetEqual(stp.operators.all(), [self.operator])

    def test_duplicate_code_is_rejected_whatever_the_letter_case(self):
        response = self.client.post(
            reverse("stations:stp_create"), self.stp_data(code="up-01")
        )
        self.assertContains(response, "STP with this STP code already exists")

    def test_invalid_values_are_rejected(self):
        for change in [{"capacity_mld": "0"}, {"capacity_mld": "-5"}, {"city": ""}]:
            with self.subTest(change=change):
                response = self.client.post(
                    reverse("stations:stp_create"), self.stp_data(**change)
                )
                self.assertIn(next(iter(change)), response.context["form"].errors)

    def test_only_operators_can_be_assigned(self):
        response = self.client.post(
            reverse("stations:stp_create"), self.stp_data(operators=[self.viewer.pk])
        )
        self.assertIn("operators", response.context["form"].errors)

    def test_edit_form_shows_the_saved_date(self):
        STP.objects.filter(pk=self.kanpur.pk).update(installation_date="2020-03-09")
        response = self.client.get(reverse("stations:stp_update", args=[self.kanpur.pk]))
        self.assertContains(response, 'type="date" name="installation_date" value="2020-03-09"')

    def test_delete_stp_also_removes_its_sites(self):
        response = self.client.post(reverse("stations:stp_delete", args=[self.kanpur.pk]))
        self.assertRedirects(response, reverse("stations:stp_list"))
        self.assertFalse(Site.objects.filter(pk=self.inlet.pk).exists())

    def test_search_and_filters(self):
        for query in [
            {"q": "kanpur up-01"},
            {"state": self.kanpur.state_id},
            {"category": "ngp"},
            {"status": "operational"},
            {"min_capacity": "100"},
        ]:
            with self.subTest(query=query):
                response = self.client.get(reverse("stations:stp_list"), query)
                self.assertQuerySetEqual(response.context["stps"], [self.kanpur])
        response = self.client.get(reverse("stations:stp_list"), {"max_capacity": "40"})
        self.assertQuerySetEqual(response.context["stps"], [self.pune])


class SitePageTests(StationsTestCase):
    def test_create_site(self):
        self.client.post(reverse("stations:site_create"), self.site_data())
        self.assertEqual(self.kanpur.sites.count(), 2)

    def test_second_inlet_gives_a_clear_message(self):
        response = self.client.post(
            reverse("stations:site_create"), self.site_data(site_type="inlet")
        )
        self.assertContains(response, "This STP already has a site of this type.")
        self.assertEqual(self.kanpur.sites.count(), 1)

    def test_add_link_preselects_stp_and_type(self):
        response = self.client.get(
            reverse("stations:site_create"),
            {"stp": self.kanpur.pk, "site_type": "outlet"},
        )
        self.assertContains(response, f'<option value="{self.kanpur.pk}" selected>')
        self.assertContains(response, '<option value="outlet" selected>')

    def test_activate_and_deactivate(self):
        url = reverse("stations:site_toggle_active", args=[self.inlet.pk])
        for expected in [False, True]:
            self.client.post(url)
            self.inlet.refresh_from_db()
            self.assertEqual(self.inlet.is_active, expected)

    def test_search_and_filters(self):
        Site.objects.filter(pk=self.pune_site.pk).update(is_active=False)
        for query in [
            {"q": "kanpur"},
            {"state": self.kanpur.state_id},
            {"monitoring": "active"},
        ]:
            with self.subTest(query=query):
                response = self.client.get(reverse("stations:site_list"), query)
                self.assertQuerySetEqual(response.context["sites"], [self.inlet])
        response = self.client.get(reverse("stations:site_list"), {"site_type": "outlet"})
        self.assertQuerySetEqual(response.context["sites"], [])


class PermissionTests(StationsTestCase):
    def test_operator_sees_only_assigned_stps_and_sites(self):
        self.client.force_login(self.operator)
        response = self.client.get(reverse("stations:stp_list"))
        self.assertQuerySetEqual(response.context["stps"], [self.kanpur])
        response = self.client.get(reverse("stations:site_list"))
        self.assertQuerySetEqual(response.context["sites"], [self.inlet])
        for obj, status in [
            (self.kanpur, 200),
            (self.inlet, 200),
            (self.pune, 404),
            (self.pune_site, 404),
        ]:
            with self.subTest(obj=str(obj)):
                response = self.client.get(obj.get_absolute_url())
                self.assertEqual(response.status_code, status)

    def test_viewer_sees_everything(self):
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("stations:stp_list"))
        self.assertEqual(len(response.context["stps"]), 2)
        self.assertNotContains(response, "Add STP")

    def test_only_super_admins_can_change_anything(self):
        stp, site = [self.kanpur.pk], [self.inlet.pk]
        urls = [
            reverse("stations:stp_create"),
            reverse("stations:stp_update", args=stp),
            reverse("stations:stp_delete", args=stp),
            reverse("stations:site_create"),
            reverse("stations:site_update", args=site),
            reverse("stations:site_toggle_active", args=site),
        ]
        for person in [self.operator, self.viewer]:
            self.client.force_login(person)
            for url in urls:
                with self.subTest(user=person.username, url=url):
                    self.assertEqual(self.client.post(url).status_code, 403)

    def test_pages_require_login(self):
        self.client.logout()
        for name in ["stp_list", "site_list"]:
            response = self.client.get(reverse(f"stations:{name}"))
            self.assertEqual(response.status_code, 302)


class AuditTests(StationsTestCase):
    def test_create_edit_and_delete_are_logged(self):
        self.client.post(reverse("stations:stp_create"), self.stp_data())
        stp = STP.objects.get(code="BR-01")
        edit_url = reverse("stations:stp_update", args=[stp.pk])
        self.client.post(edit_url, self.stp_data(city="Gaya", operators=[self.operator.pk]))
        self.client.post(reverse("stations:stp_delete", args=[stp.pk]))

        deleted, updated, created = AuditLog.objects.all()
        self.assertEqual(
            [created.action, updated.action, deleted.action],
            ["create", "update", "delete"],
        )
        self.assertEqual(
            updated.changes, {"City": ["Patna", "Gaya"], "Operators": ["", "operator"]}
        )
        self.assertEqual(deleted.object_label, "Patna STP (BR-01)")
        self.assertEqual(deleted.object_id, stp.pk)
        self.assertEqual(deleted.user, self.admin)

    def test_saving_without_changes_is_not_logged(self):
        self.client.post(reverse("stations:stp_create"), self.stp_data())
        stp = STP.objects.get(code="BR-01")
        self.client.post(
            reverse("stations:stp_update", args=[stp.pk]), self.stp_data()
        )
        self.assertEqual(AuditLog.objects.count(), 1)
