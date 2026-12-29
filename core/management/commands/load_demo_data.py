"""
Fills an empty database with made-up plants, readings, limits and alerts.

    python manage.py load_demo_data
    python manage.py load_demo_data --days 7 --minutes 15

The README explains how to use a separate database for this.
"""

import random
import secrets
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from alerts.models import Alert, ParameterThreshold
from alerts.services import create_alerts
from core import demo
from readings.models import Parameter, Reading, RefusedDuplicate, update_last_data_received
from stations.models import STP, Site, State
from tickets.models import Ticket
from tickets.services import open_tickets

# Invented numbers that make the alerts page interesting. They are not a standard.
EXAMPLE_LIMITS = [
    ("bod", None, 30),
    ("cod", None, 75),
    ("tss", None, 45),
    ("ph", 6.5, 8.5),
]

USERS = [
    ("demo_admin", User.Role.SUPER_ADMIN),
    ("demo_operator", User.Role.OPERATOR),
    ("demo_viewer", User.Role.VIEWER),
    ("demo_customer", User.Role.CUSTOMER),
    ("demo_technician", User.Role.TECHNICIAN),
]


class Command(BaseCommand):
    help = "Fill an empty database with made-up data for a demonstration."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=60, help="Days of readings.")
        parser.add_argument(
            "--minutes",
            type=int,
            default=240,
            choices=[15, 30, 60, 120, 240],
            help="Minutes between two readings.",
        )
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Do nothing, without an error, if the database already has data.",
        )

    @transaction.atomic  # If anything fails, nothing is kept.
    def handle(self, *args, **options):
        # Never mix made-up numbers with real ones.
        if STP.objects.exists() or User.objects.filter(username__startswith="demo_").exists():
            if options["if_empty"]:
                self.stdout.write("The database already has data, so no demo data was added.")
                return
            raise CommandError(
                "This database already has STPs or demo users, so nothing was added. "
                "The README explains how to use a separate database for the demo."
            )
        # The same "random" numbers every time, so screenshots can be repeated.
        self.random = random.Random(2026)
        self.days = options["days"]
        self.minutes = options["minutes"]

        password = secrets.token_urlsafe(12)
        users = self.create_users(password)
        operator = users[User.Role.OPERATOR]
        self.create_limits()
        readings = []
        for number, plant in enumerate(demo.PLANTS, start=1):
            readings += self.create_plant(number, plant, users)
        alerts = self.create_alerts(readings, operator)
        self.create_tickets(operator, users[User.Role.TECHNICIAN])

        self.stdout.write(
            self.style.SUCCESS(
                f"Added {len(demo.PLANTS)} STPs, {len(readings)} readings and {alerts} alerts."
            )
        )
        self.stdout.write(f"Users: {', '.join(name for name, _ in USERS)}")
        self.stdout.write(f"Password for all of them (shown only once): {password}")

    def create_users(self, password):
        return {
            role: User.objects.create_user(
                name, password=password, role=role, first_name="Demo", last_name=role.label
            )
            for name, role in USERS
        }

    def create_limits(self):
        for code, lowest, highest in EXAMPLE_LIMITS:
            ParameterThreshold.objects.create(
                parameter=Parameter.objects.get(code=code),
                site_type=Site.SiteType.OUTLET,
                min_value=lowest,
                max_value=highest,
                source="Example value for the demo, not a standard",
            )

    def create_plant(self, number, plant, users):
        name, city, state, capacity, category, status, _ = plant
        started = timezone.localdate() - timedelta(days=self.days + 30)
        stp = STP.objects.create(
            name=name,
            code=demo.plant_code(number),
            city=city,
            state=State.objects.get(name=state),
            address="Made-up plant for demonstration",
            capacity_mld=capacity,
            phase="Phase 1",
            category=category,
            status=status,
            installation_date=started,
        )
        if number <= 2:
            stp.operators.add(users[User.Role.OPERATOR])
        if number == 1:
            stp.customers.add(users[User.Role.CUSTOMER])
        if number <= 3:
            stp.technicians.add(users[User.Role.TECHNICIAN])

        readings = []
        for site_type in Site.SiteType:
            site = Site.objects.create(
                stp=stp,
                name=f"{name} {site_type.label.lower()}",
                code=f"{stp.code}-{'IN' if site_type == 'inlet' else 'OUT'}",
                site_type=site_type,
                installation_date=started,
                # The last plant shows what a site without a schedule looks like.
                expected_interval=None if number == 6 else self.minutes,
            )
            # One site stopped sending three days ago.
            silent_days = 3 if site.code == demo.SILENT_SITE_CODE else 0
            readings += self.create_readings(site, silent_days)
        return readings

    def create_readings(self, site, silent_days):
        is_outlet = site.site_type == Site.SiteType.OUTLET
        now = timezone.now()
        midnight = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
        moment = midnight - timedelta(days=self.days - 1)
        totalizer = demo.FIRST_TOTALIZER

        readings = []
        while moment < now - timedelta(days=silent_days):
            # Inlet samples are taken first, outlet samples a little later.
            if is_outlet:
                delay = self.random.randint(self.minutes // 12, self.minutes // 6)
            else:
                delay = self.random.randint(0, self.minutes // 16)
            values = demo.make_values(self.random, site, self.minutes, totalizer)
            totalizer = values["totalizer"]
            # The faulty sensors broke two days ago.
            if moment > now - timedelta(days=2):
                demo.add_faults(self.random, site, values)
            reading = Reading(
                site=site, reading_at=moment + timedelta(minutes=delay), **values
            )
            # Now and then a reading is missing, as at a real plant.
            if reading.reading_at <= now and self.random.random() > 0.06:
                readings.append(reading)
            moment += timedelta(minutes=self.minutes)

        Reading.objects.bulk_create(readings)
        update_last_data_received([site.pk])
        if site.code == demo.STUCK_SENSOR[0]:
            # This site also sent some of its readings twice.
            RefusedDuplicate.objects.bulk_create(
                [
                    RefusedDuplicate(site=site, reading_at=reading.reading_at)
                    for reading in readings[-5:]
                ]
            )
        return readings

    def create_alerts(self, readings, operator):
        count = create_alerts(readings)
        # Handle the older alerts, so every status appears in the demo.
        acknowledged_before = timezone.now() - timedelta(days=self.days / 8)
        resolved_before = timezone.now() - timedelta(days=self.days / 2)
        for alert in Alert.objects.filter(
            reading__reading_at__lt=acknowledged_before
        ).select_related("reading"):
            alert.change_status(Alert.Status.ACKNOWLEDGED, operator)
            if alert.reading.reading_at < resolved_before:
                alert.change_status(
                    Alert.Status.RESOLVED, operator, "Checked at the plant (demo)."
                )
        return count

    def create_tickets(self, operator, technician):
        """Tickets for the faulty sensors, and one that was finished earlier."""
        open_tickets()
        dead_site, dead_parameter = demo.DEAD_SENSOR
        dead = Ticket.objects.filter(
            site__code=dead_site, parameter__code=dead_parameter
        ).first()
        if dead:
            self.work_on(dead, operator, technician)

        finished = Ticket.objects.create(
            site=Site.objects.get(code=f"{demo.plant_code(1)}-IN"),
            parameter=Parameter.objects.get(code="bod"),
            description="The BOD values look too low since the last cleaning (demo).",
        )
        finished.events.create(user=operator, action="Opened")
        self.work_on(finished, operator, technician)
        finished.set_status(Ticket.Status.RESOLVED)
        finished.save()
        finished.events.create(
            user=technician,
            action="Resolved",
            note="The sensor head was dirty. Cleaned and calibrated (demo).",
        )
        # Spread the steps over an earlier day, instead of all of them now.
        started = timezone.now() - timedelta(days=5)
        Ticket.objects.filter(pk=finished.pk).update(
            created_at=started, resolved_at=started + timedelta(hours=9)
        )
        for event, hours in zip(finished.events.all(), [0, 1, 3, 9]):
            event.created_at = started + timedelta(hours=hours)
            event.save()

    def work_on(self, ticket, operator, technician):
        ticket.technician = technician
        ticket.set_status(Ticket.Status.IN_PROGRESS)
        ticket.save()
        ticket.events.create(user=operator, action=f"Assigned to {technician}")
        ticket.events.create(user=technician, action="In progress")
