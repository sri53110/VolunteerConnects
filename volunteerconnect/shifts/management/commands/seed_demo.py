"""Synthetic demo data only: no real names, contact details or IDs."""
import os
import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from shifts.models import Event, Shift, Volunteer, Zone

User = get_user_model()


class Command(BaseCommand):
    help = "Create synthetic demo users, zones, events and shifts."

    def handle(self, *args, **options):
        password = os.environ.get("SEED_PASSWORD") or secrets.token_urlsafe(12)
        north, _ = Zone.objects.get_or_create(name="North Zone")
        south, _ = Zone.objects.get_or_create(name="South Zone")

        def make(username, role, zone=None):
            user, created = User.objects.get_or_create(username=username)
            if created:
                user.set_password(password)
                user.save()
            Volunteer.objects.update_or_create(user=user, defaults={"role": role, "zone": zone})
            return Volunteer.objects.get(user=user)

        organizer = make("organizer1", Volunteer.ORGANIZER)
        make("admin1", Volunteer.ADMIN)
        make("lead_north", Volunteer.ZONE_LEAD, north)
        make("lead_south", Volunteer.ZONE_LEAD, south)
        for i in range(1, 7):
            make(f"volunteer{i}", Volunteer.VOLUNTEER, north if i % 2 else south)

        today = timezone.localdate()
        cleanup, _ = Event.objects.get_or_create(
            name="Riverside Cleanup Weekend",
            defaults={"description": "Synthetic demo event", "starts_on": today, "ends_on": today + timedelta(days=3)},
        )
        drive, _ = Event.objects.get_or_create(
            name="Community Food Drive",
            defaults={"description": "Synthetic demo event", "starts_on": today, "ends_on": today + timedelta(days=3)},
        )

        base = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1, hours=1)
        rows = [
            (cleanup, north, "Morning litter pick", 0, 3, 3),
            (cleanup, north, "Recycling sort (clashes with litter pick)", 2, 5, 2),
            (drive, south, "Pantry packing", 4, 7, 4),
            (drive, south, "Delivery runs", 8, 11, 1),
            (cleanup, north, "Evening teardown", 24, 27, 5),
        ]
        for event, zone, title, start_h, end_h, cap in rows:
            Shift.objects.get_or_create(
                title=title,
                event=event,
                defaults=dict(zone=zone, start=base + timedelta(hours=start_h), end=base + timedelta(hours=end_h),
                              capacity=cap, status=Shift.PUBLISHED, created_by=organizer),
            )
        for i in range(1, 66):
            event = cleanup if i % 2 else drive
            zone = north if i % 2 else south
            start = base + timedelta(days=(i - 1) // 22, hours=((i - 1) % 11) * 2)
            Shift.objects.get_or_create(
                title=f"Community volunteer shift {i:02d}",
                event=event,
                defaults=dict(
                    zone=zone,
                    start=start,
                    end=start + timedelta(hours=2),
                    capacity=4 + i % 8,
                    status=Shift.PUBLISHED,
                    created_by=organizer,
                ),
            )
        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        self.stdout.write("Users: organizer1, admin1, lead_north, lead_south, volunteer1..volunteer6")
        if not os.environ.get("SEED_PASSWORD"):
            self.stdout.write(f"Generated password for NEW users (shown once): {password}")
