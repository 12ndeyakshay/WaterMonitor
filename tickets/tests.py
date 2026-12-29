from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core import demo
from readings.models import Parameter, Reading
from stations.models import STP, Site
from trust.tests import TrustTestCase

from .models import Ticket, TicketEvent
from .services import open_tickets


class TicketTestCase(TrustTestCase):
    """The Kanpur inlet reports every hour. "now" is a moment on 2 March 2026."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.technician = cls.make_technician("ravi", cls.site.stp)
        cls.other_technician = cls.make_technician("meena", cls.other_site.stp)
        cls.ph = Parameter.objects.get(code="ph")
        # The other plant is not part of the automatic checks here.
        STP.objects.filter(pk=cls.other_site.stp_id).update(status="maintenance")

    @staticmethod
    def make_technician(name, stp):
        user = User.objects.create_user(name, role=User.Role.TECHNICIAN)
        stp.technicians.add(user)
        return user

    def check_at(self, hour):
        return open_tickets(self.ist(2026, 3, 2) + timedelta(hours=hour))

    def make_ticket(self, **values):
        return Ticket.objects.create(
            **{"site": self.site, "parameter": self.ph, "description": "Test", **values}
        )

    def update(self, ticket, **data):
        return self.client.post(
            ticket.get_absolute_url(), {"status": ticket.status, "note": "", **data}
        )


class OpenTicketsTests(TicketTestCase):
    def setUp(self):
        # Only pH counts in these tests. BOD was measured once, in January.
        Reading.objects.filter(pk=self.reading.pk).update(bod=None)

    def resolve(self, ticket, hour):
        ticket.set_status("resolved")
        ticket.resolved_at = self.ist(2026, 3, 2) + timedelta(hours=hour)
        ticket.save()

    def test_healthy_sensor_gets_no_ticket(self):
        self.read(*self.varied)
        self.assertEqual(self.check_at(10), [])

    def test_stuck_sensor_gets_one_ticket(self):
        self.read(7.1, *[7.2] * 9)
        [ticket] = self.check_at(10)
        self.assertEqual((ticket.problem, ticket.parameter), ("stuck", self.ph))
        self.assertIn("7.20 since 02 Mar 2026, 01:00", ticket.description)
        event = ticket.events.get()
        self.assertEqual((event.action, event.is_automatic), ("Opened", True))
        self.assertEqual(self.check_at(10), [])  # Not a second one

    def test_after_a_repair_only_new_readings_count(self):
        self.read(*[7.2] * 24)
        [ticket] = self.check_at(10)
        self.resolve(ticket, hour=10)
        self.assertEqual(self.check_at(12), [])
        # Still the same value seven hours later: it was not repaired.
        self.assertEqual(len(self.check_at(18)), 1)

    def test_silent_sensor(self):
        self.read(*self.varied)
        cod = [100, 110, 120, 130, 125, 135, 120, 110, 115, 120, 130, 140]
        self.read(*cod, code="cod", first_hour=10)
        [ticket] = self.check_at(22)
        self.assertEqual((ticket.problem, ticket.parameter), ("silent", self.ph))
        self.resolve(ticket, hour=22)
        self.assertEqual(self.check_at(22), [])

    def test_silent_site_gets_one_ticket(self):
        self.read(*self.varied)
        self.read(100, 110, 120, code="cod", first_hour=10)
        [ticket] = self.check_at(20)
        self.assertEqual((ticket.problem, ticket.parameter), ("silent", None))
        self.assertIn("02 Mar 2026, 12:00", ticket.description)
        self.assertEqual(self.check_at(21), [])

        # One sensor is back. The other is still covered by the site's ticket.
        self.read(100, 110, code="cod", first_hour=20)
        self.assertEqual(self.check_at(22), [])

        self.resolve(ticket, hour=22)
        self.assertEqual(self.check_at(22), [])
        self.read(100, 110, code="cod", first_hour=22)
        [ticket] = self.check_at(26)[:1]
        self.assertEqual(ticket.problem, "silent")

    def test_sudden_changes_need_to_repeat(self):
        self.read(7, 7.1, 7.2, 12, 7.1, 7, 12, 7.2)
        self.assertEqual(self.check_at(8), [])
        self.read(12, 7, first_hour=8)
        [ticket] = self.check_at(10)
        self.assertEqual(ticket.problem, "jumps")
        self.assertIn("3 sudden changes", ticket.description)

    def test_a_person_already_opened_a_ticket(self):
        self.make_ticket()
        self.read(*[7.2] * 10)
        self.assertEqual(self.check_at(10), [])

    def test_plants_that_are_not_operational_are_skipped(self):
        self.read(*[7.2] * 10)
        for status in ["maintenance", "closed"]:
            STP.objects.filter(pk=self.site.stp_id).update(status=status)
            self.assertEqual(self.check_at(10), [])

    def test_database_refuses_a_second_ticket(self):
        for values in [{}, {"parameter": None, "problem": "silent"}]:
            self.make_ticket(status="resolved", **values)
            self.make_ticket(**values)
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.make_ticket(**values)
        # People may report several different things about one site.
        self.make_ticket(parameter=None)
        self.make_ticket(parameter=None)

    def test_command_and_button(self):
        output = StringIO()
        call_command("check_sensors", stdout=output)
        self.assertEqual(output.getvalue().count("opened"), 1)  # Runs only once
        self.assertIn("opened 1 tickets", output.getvalue())  # Silent since January
        url = reverse("tickets:ticket_check")
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.client.post(url, follow=True), "New tickets: 0.")


class WorkTests(TicketTestCase):
    def setUp(self):
        super().setUp()
        self.ticket = self.make_ticket()

    def test_the_whole_way_from_open_to_resolved(self):
        self.update(self.ticket, technician=self.technician.pk)
        self.client.force_login(self.technician)
        self.update(self.ticket, status="in_progress")
        response = self.update(self.ticket, status="resolved")
        self.assertContains(response, "Please say what was found and done.")
        self.update(self.ticket, status="resolved", note="Cable replaced")

        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, "resolved")
        self.assertEqual(self.ticket.technician, self.technician)
        self.assertIsNotNone(self.ticket.resolved_at)
        self.assertEqual(
            list(self.ticket.events.values_list("user__username", "action", "note")),
            [
                ("operator", "Assigned to ravi", ""),
                ("ravi", "In progress", ""),
                ("ravi", "Resolved", "Cable replaced"),
            ],
        )
        # Finished work cannot be changed by the technician any more.
        self.assertEqual(self.update(self.ticket, note="More").status_code, 403)

    def test_reopening(self):
        self.ticket.set_status("resolved")
        self.ticket.save()
        self.update(self.ticket, status="open")
        self.ticket.refresh_from_db()
        self.assertEqual((self.ticket.status, self.ticket.resolved_at), ("open", None))
        self.assertEqual(self.ticket.events.get().action, "Reopened")

    def test_reopening_is_refused_while_there_is_a_newer_ticket(self):
        self.ticket.set_status("resolved")
        self.ticket.save()
        self.make_ticket()
        self.assertContains(self.update(self.ticket, status="open"), "already has a ticket")

    def test_only_notes_and_empty_changes(self):
        self.assertContains(self.update(self.ticket), "Nothing was changed.")
        self.update(self.ticket, note="Spare part ordered")
        self.assertEqual(self.ticket.events.get().action, "Note")

    def test_only_technicians_of_the_plant_can_be_chosen(self):
        for user in [self.other_technician, self.viewer]:
            response = self.update(self.ticket, technician=user.pk)
            self.assertContains(response, "Select a valid choice")
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.technician)

    def test_technician_cannot_take_or_pass_on_a_ticket(self):
        self.client.force_login(self.technician)
        page = self.client.get(self.ticket.get_absolute_url())
        self.assertNotContains(page, "Update this ticket")
        self.assertEqual(self.update(self.ticket, note="Hello").status_code, 403)

        colleague = self.make_technician("kiran", self.site.stp)
        Ticket.objects.filter(pk=self.ticket.pk).update(technician=self.technician)
        self.update(self.ticket, note="Please take over", technician=colleague.pk)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.technician, self.technician)

    def test_technician_who_lost_the_plant(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(technician=self.technician)
        self.site.stp.technicians.clear()
        # The operator can still save the ticket without changing the technician.
        response = self.update(self.ticket, note="Hi", technician=self.technician.pk)
        self.assertRedirects(response, self.ticket.get_absolute_url())
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.technician, self.technician)
        self.client.force_login(self.technician)
        self.assertEqual(self.update(self.ticket, note="Hello").status_code, 404)


class PageTests(TicketTestCase):
    def setUp(self):
        super().setUp()
        self.ticket = self.make_ticket(technician=self.technician)
        self.other = self.make_ticket(site=self.other_site)
        self.url = reverse("tickets:ticket_list")

    def test_who_sees_what(self):
        customer = User.objects.create_user("customer", role=User.Role.CUSTOMER)
        self.site.stp.customers.add(customer)
        for user, visible, detail, other in [
            (self.admin, 2, 200, 200),
            (self.viewer, 2, 200, 200),
            (self.operator, 1, 200, 404),
            (self.technician, 1, 200, 404),
            (customer, None, 403, 403),
        ]:
            with self.subTest(user=user.username):
                self.client.force_login(user)
                page = self.client.get(self.url)
                if visible is None:
                    self.assertEqual(page.status_code, 403)
                    home = self.client.get(reverse("dashboard:home"))
                    self.assertNotContains(home, self.url)
                else:
                    self.assertEqual(len(page.context["tickets"]), visible)
                for ticket, status in [(self.ticket, detail), (self.other, other)]:
                    response = self.client.get(ticket.get_absolute_url())
                    self.assertEqual(response.status_code, status)

    def test_viewer_can_only_look(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.update(self.ticket, note="Hello").status_code, 403)
        self.assertEqual(self.client.get(reverse("tickets:ticket_create")).status_code, 403)
        self.assertFalse(TicketEvent.objects.exists())

    def test_filters(self):
        self.client.force_login(self.admin)
        self.make_ticket(status="resolved", problem="stuck")
        for query, count in [
            ({}, 3),
            ({"status": "unresolved"}, 2),
            ({"status": "resolved"}, 1),
            ({"problem": "stuck"}, 1),
            ({"technician": self.technician.pk}, 1),
            ({"technician": "null"}, 2),
            ({"stp": self.other_site.stp_id}, 1),
            ({"q": "pune"}, 1),
        ]:
            with self.subTest(query=query):
                tickets = self.client.get(self.url, query).context["tickets"]
                self.assertEqual(len(tickets), count)
        # Resolved tickets come last.
        self.assertEqual(self.client.get(self.url).context["tickets"][2].status, "resolved")

    def test_opening_a_ticket_by_hand(self):
        url = reverse("tickets:ticket_create")
        page = self.client.get(url, {"site": self.site.pk, "parameter": self.ph.pk})
        self.assertContains(page, "selected", count=2)
        data = {"site": self.site.pk, "parameter": self.ph.pk, "description": "Leaks"}
        self.assertContains(self.client.post(url, data), "already has a ticket")
        page = self.client.post(url, {**data, "parameter": ""}, follow=True)
        self.assertContains(page, "Whole site")
        self.assertContains(page, "Leaks")
        # Another plant is not in the list of this operator.
        page = self.client.post(url, {**data, "site": self.other_site.pk})
        self.assertContains(page, "Select a valid choice")

    def test_technician_overview(self):
        url = reverse("tickets:technician_list")
        self.assertEqual(self.client.get(url).status_code, 403)
        done = self.make_ticket(technician=self.technician, status="resolved")
        now = timezone.now()
        Ticket.objects.filter(pk=done.pk).update(
            created_at=now - timedelta(hours=6), resolved_at=now - timedelta(hours=2)
        )
        for note in ["one", "two"]:
            self.ticket.events.create(user=self.technician, action="Note", note=note)
        self.client.force_login(self.admin)
        page = self.client.get(url)
        people = {person.username: person for person in page.context["technicians"]}
        ravi = people["ravi"]
        self.assertEqual((ravi.open_count, ravi.working_count, ravi.resolved_count), (1, 0, 1))
        self.assertAlmostEqual(ravi.average_hours, 4)
        self.assertIsNotNone(ravi.last_activity)
        self.assertIsNone(people["meena"].last_activity)

    def test_login_is_needed(self):
        self.client.logout()
        for url in [self.url, self.ticket.get_absolute_url()]:
            self.assertEqual(self.client.get(url).status_code, 302)


class TechnicianRoleTests(TicketTestCase):
    def test_technician_sees_only_assigned_plants_and_cannot_add_readings(self):
        self.client.force_login(self.technician)
        for name in ["stations:site_list", "readings:reading_list", "trust:sensor_list"]:
            page = self.client.get(reverse(name))
            self.assertContains(page, "Kanpur")
            self.assertNotContains(page, "Pune")
        for name in ["readings:reading_create", "readings:upload_create", "accounts:user_list"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_super_admin_assigns_plants_to_a_technician(self):
        self.client.force_login(self.admin)
        url = reverse("accounts:user_stps", args=[self.technician.pk])
        self.client.post(url, {"stps": [self.other_site.stp_id]})
        self.assertEqual(self.technician.technician_stps.get(), self.other_site.stp)
        self.assertContains(self.client.get(reverse("accounts:user_list")), "Technician")


class DemoTicketTests(TestCase):
    def test_demo_has_tickets_in_every_status(self):
        call_command("load_demo_data", "--days=7", "--minutes=60", stdout=StringIO())
        tickets = {(t.site.code, t.parameter and t.parameter.code): t for t in Ticket.objects.all()}
        self.assertEqual(tickets[demo.STUCK_SENSOR].problem, "stuck")
        self.assertEqual(tickets[demo.DEAD_SENSOR].status, "in_progress")
        self.assertEqual(tickets[demo.SILENT_SITE_CODE, None].problem, "silent")
        self.assertEqual(
            set(Ticket.objects.values_list("status", flat=True)), set(Ticket.Status.values)
        )
        self.assertFalse(Site.objects.filter(code="DEMO-05-IN", tickets__isnull=False).exists())
