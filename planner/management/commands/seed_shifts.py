import datetime as dt
import random

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from planner.models import Event, Shift, Zone

ZONES = [
    ("Registration Desk", "Main Entrance"),
    ("Food and Water Station", "Central Courtyard"),
    ("First Aid Post", "Block B"),
    ("Cleanup Crew", "Open Grounds"),
    ("Kids Activity Corner", "Community Hall"),
    ("Parking and Crowd Support", "Gate 2"),
    ("Information Desk", "Main Lobby"),
]

EVENTS = [
    ("City Cleanup Drive", "Riverside Park", "Join neighbours to clean the riverside and collect waste."),
    ("Community Food Festival", "Town Square", "A weekend food festival raising funds for local shelters."),
    ("Blood Donation Camp", "District Hospital", "Help donors register, rest and stay comfortable."),
    ("Charity Run 5K", "Lake View Ground", "A fun run supporting education for children."),
    ("Winter Clothing Drive", "Central Library", "Collect, sort and hand out warm clothes."),
    ("Tree Plantation Week", "City Forest Trail", "Plant and water saplings along the forest trail."),
    ("Senior Citizens Day", "Community Center", "A day of games, meals and company for senior citizens."),
    ("School Supplies Fair", "Government School Hall", "Pack and distribute notebooks and school kits."),
]

ROLES = [
    ("Morning Setup Team", "Help set up tables, banners and supplies before doors open."),
    ("Welcome and Check-in", "Greet visitors, check in volunteers and hand out wristbands."),
    ("Crowd and Queue Support", "Guide visitors, keep queues moving and answer questions."),
    ("Food Serving Shift", "Serve meals and keep the serving area clean and stocked."),
    ("Water and Refreshments", "Hand out water and refreshments to participants."),
    ("Sorting and Packing", "Sort donations and pack them into labelled boxes."),
    ("First Aid Assistant", "Support the medical team and guide people who need help."),
    ("Kids Corner Helper", "Run simple games and activities for children."),
    ("Information Desk", "Answer questions and give directions to visitors."),
    ("Cleanup and Closing", "Tidy up, pack away equipment and help close the venue."),
]

OFFSETS = [2, 6, 10, 15, 21, 28, 35, 45]


class Command(BaseCommand):
    help = "Create sample zones, events and shifts (skips if shifts already exist)."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=75)
        parser.add_argument("--force", action="store_true")

    def handle(self, *args, **opts):
        try:
            with transaction.atomic():
                self.run(opts["count"], opts["force"])
        except Exception as exc:
            self.stderr.write("seed_shifts failed: %r" % (exc,))

    def run(self, count, force):
        if Shift.objects.exists() and not force:
            self.stdout.write("seed_shifts: shifts already exist, skipping")
            return
        rng = random.Random(42)
        User = get_user_model()
        owner = User.objects.filter(is_superuser=True).first() or User.objects.first()
        if owner is None:
            owner = User.objects.create_user(username="organizer")
        now = timezone.localtime() if settings.USE_TZ else dt.datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)

        zones = []
        for name, location in ZONES:
            zone, _ = Zone.objects.get_or_create(name=name, defaults={"location": location})
            zones.append(zone)

        events = []
        for (title, venue, desc), off in zip(EVENTS, OFFSETS):
            base = today + dt.timedelta(days=off)
            event, _ = Event.objects.update_or_create(
                title=title,
                defaults={
                    "description": desc,
                    "venue": venue,
                    "starts_at": base + dt.timedelta(hours=7),
                    "ends_at": base + dt.timedelta(days=4, hours=21),
                    "published": True,
                    "created_by": owner,
                },
            )
            events.append((event, base))

        made = 0
        for i in range(count):
            event, base = events[i % len(events)]
            role, desc = ROLES[i % len(ROLES)]
            day = base + dt.timedelta(days=rng.randint(0, 3))
            start = day + dt.timedelta(hours=rng.choice([8, 9, 10, 13, 15]))
            end = start + dt.timedelta(hours=rng.choice([2, 3, 4]))
            Shift.objects.create(
                event=event,
                zone=rng.choice(zones),
                title=role,
                description=desc,
                starts_at=start,
                ends_at=end,
                capacity=rng.randint(3, 20),
                status="OPEN",
            )
            made += 1
        self.stdout.write("seed_shifts: created %d shifts across %d events" % (made, len(events)))
