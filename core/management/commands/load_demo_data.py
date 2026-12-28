"""
Fills an empty database with made-up plants, readings, limits and alerts.

    python manage.py load_demo_data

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
from readings.models import Parameter, Reading, update_last_data_received
from stations.models import STP, Site, State

DAYS = 60
HOURS_BETWEEN_READINGS = 4

# Name, city, state, capacity (MLD), category, status, and the share of
# pollution left in the outlet water. Above 1 means the water got worse.
PLANTS = [
    ("Riverside STP", "Lucknow", "Uttar Pradesh", 45, "ngp", "operational", 0.08),
    ("Lakeview STP", "Bhopal", "Madhya Pradesh", 30, "ngp", "operational", 0.12),
    ("Green Valley STP", "Pune", "Maharashtra", 60, "non_ngp", "operational", 0.10),
    ("Harbour STP", "Surat", "Gujarat", 80, "non_ngp", "operational", 0.17),
    ("Old Mill STP", "Patna", "Bihar", 25, "ngp", "maintenance", 1.05),
    ("Hillside STP", "Kanpur", "Uttar Pradesh", 15, "ngp", "operational", 0.14),
]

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
]


class Command(BaseCommand):
    help = "Fill an empty database with made-up data for a demonstration."

    @transaction.atomic  # If anything fails, nothing is kept.
    def handle(self, *args, **options):
        # Never mix made-up numbers with real ones.
        if STP.objects.exists() or User.objects.filter(username__startswith="demo_").exists():
            raise CommandError(
                "This database already has STPs or demo users, so nothing was added. "
                "The README explains how to use a separate database for the demo."
            )
        # The same "random" numbers every time, so screenshots can be repeated.
        self.random = random.Random(2026)

        password = secrets.token_urlsafe(12)
        operator = self.create_users(password)
        self.create_limits()
        readings = []
        for number, plant in enumerate(PLANTS, start=1):
            readings += self.create_plant(number, plant, operator)
        alerts = self.create_alerts(readings, operator)

        self.stdout.write(
            self.style.SUCCESS(
                f"Added {len(PLANTS)} STPs, {len(readings)} readings and {alerts} alerts."
            )
        )
        self.stdout.write(f"Users: {', '.join(name for name, _ in USERS)}")
        self.stdout.write(f"Password for all three (shown only once): {password}")

    def create_users(self, password):
        users = {
            role: User.objects.create_user(
                name, password=password, role=role, first_name="Demo", last_name=role.label
            )
            for name, role in USERS
        }
        return users[User.Role.OPERATOR]

    def create_limits(self):
        for code, lowest, highest in EXAMPLE_LIMITS:
            ParameterThreshold.objects.create(
                parameter=Parameter.objects.get(code=code),
                site_type=Site.SiteType.OUTLET,
                min_value=lowest,
                max_value=highest,
                source="Example value for the demo, not a standard",
            )

    def create_plant(self, number, plant, operator):
        name, city, state, capacity, category, status, share_left = plant
        started = timezone.localdate() - timedelta(days=DAYS + 30)
        stp = STP.objects.create(
            name=name,
            code=f"DEMO-{number:02}",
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
            stp.operators.add(operator)

        readings = []
        for site_type in Site.SiteType:
            site = Site.objects.create(
                stp=stp,
                name=f"{name} {site_type.label.lower()}",
                code=f"DEMO-{number:02}-{'IN' if site_type == 'inlet' else 'OUT'}",
                site_type=site_type,
                installation_date=started,
                # The last plant shows what a site without a schedule looks like.
                expected_interval=None if number == 6 else HOURS_BETWEEN_READINGS * 60,
            )
            # The fourth plant's outlet stopped sending three days ago.
            silent_days = 3 if number == 4 and site_type == "outlet" else 0
            readings += self.create_readings(site, capacity, share_left, silent_days)
        return readings

    def create_readings(self, site, capacity, share_left, silent_days):
        is_outlet = site.site_type == Site.SiteType.OUTLET
        share = share_left if is_outlet else 1
        now = timezone.now()
        midnight = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
        moment = midnight - timedelta(days=DAYS - 1)
        totalizer = 100_000

        readings = []
        while moment < now - timedelta(days=silent_days):
            # Inlet samples are taken first, outlet samples a little later.
            minutes = self.random.randint(20, 40) if is_outlet else self.random.randint(0, 15)
            flow = capacity * self.vary(0.8, 0.1)
            totalizer += flow * 1000 * HOURS_BETWEEN_READINGS / 24  # MLD to m³
            reading = Reading(
                site=site,
                reading_at=moment + timedelta(minutes=minutes),
                ph=round(self.vary(7.4, 0.05), 2),
                bod=round(self.vary(190, 0.12) * share, 1),
                cod=round(self.vary(420, 0.12) * share, 1),
                tss=round(self.vary(240, 0.12) * share, 1),
                nh4n=round(self.vary(32, 0.1) * share, 1),
                no3n=round(self.vary(9 if is_outlet else 2, 0.2), 1),
                temperature=round(self.vary(25, 0.06), 1),
                flow=round(flow, 3),
                totalizer=round(totalizer),
            )
            # Now and then a reading is missing, as at a real plant.
            if reading.reading_at <= now and self.random.random() > 0.06:
                readings.append(reading)
            moment += timedelta(hours=HOURS_BETWEEN_READINGS)

        Reading.objects.bulk_create(readings)
        update_last_data_received([site.pk])
        return readings

    def vary(self, middle, spread):
        """A random number near "middle". Most are within "spread" of it."""
        number = self.random.gauss(middle, middle * spread)
        return max(number, middle * 0.3)  # Never negative

    def create_alerts(self, readings, operator):
        count = create_alerts(readings)
        # Handle the older alerts, so every status appears in the demo.
        week_ago = timezone.now() - timedelta(days=7)
        month_ago = timezone.now() - timedelta(days=30)
        for alert in Alert.objects.filter(reading__reading_at__lt=week_ago).select_related(
            "reading"
        ):
            alert.change_status(Alert.Status.ACKNOWLEDGED, operator)
            if alert.reading.reading_at < month_ago:
                alert.change_status(
                    Alert.Status.RESOLVED, operator, "Checked at the plant (demo)."
                )
        return count
