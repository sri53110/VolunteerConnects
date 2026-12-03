import datetime as dt
import random

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import models, transaction
from django.utils import timezone

from planner.models import Shift

TITLES = [
    "Food Bank Sorting", "Community Garden Day", "Beach Clean-Up", "Senior Center Visit",
    "Animal Shelter Helper", "Reading Buddy at the Library", "Blood Drive Support",
    "Park Tree Planting", "Shelter Meal Service", "Youth Sports Coaching",
    "Neighborhood Cleanup", "After-School Tutoring", "Charity Run Marshal",
    "Clothing Drive Sorting", "Hospital Welcome Desk", "River Cleanup",
    "School Supply Packing", "Repair Cafe Assistant", "Soup Kitchen Prep",
    "Relief Supplies Packing", "Museum Guide Helper", "Grocery Delivery for Seniors",
    "Community Kitchen", "Tree Watering Crew", "Book Donation Sorting",
]
DESCRIPTIONS = [
    "Join a friendly team and help out. No experience needed, training is given on the day.",
    "Help set up, support the event, and tidy up afterwards. Light refreshments provided.",
    "A great way to meet neighbours and make a real difference. All ages welcome.",
    "Support the organisers with sorting, packing and handing out supplies.",
]
PLACES = [
    "Community Center", "City Park", "Central Library", "Town Hall", "Riverside Ground",
    "Public School Hall", "District Hospital", "Lake View Park", "Market Square", "Youth Club",
]
CATEGORIES = ["Food", "Environment", "Education", "Health", "Animals", "Community", "Seniors", "Youth"]
OPEN_WORDS = ("open", "active", "upcoming", "published", "available")


def pick_choice(f):
    keys = [c[0] for c in f.flatchoices]
    for k in keys:
        if str(k).lower() in OPEN_WORDS:
            return k
    return random.choice(keys)


def is_end(name):
    return name.startswith("end") or name.endswith("_end") or "_end_" in name or "finish" in name


def get_admin():
    User = get_user_model()
    user = User.objects.filter(is_superuser=True).first() or User.objects.first()
    if user is None:
        user = User.objects.create_user(username="organizer")
    return user


def related_obj(model, i, start, end, admin, depth):
    if issubclass(model, get_user_model()):
        return admin
    obj = model.objects.first()
    if obj is not None:
        return obj
    if depth >= 2:
        return None
    return model.objects.create(**build(model, i, start, end, admin, depth + 1))


def value_for(f, i, start, end, admin, depth):
    name = f.name.lower()
    if f.choices:
        return pick_choice(f)
    if isinstance(f, models.ForeignKey):
        return related_obj(f.related_model, i, start, end, admin, depth)
    if isinstance(f, models.DateTimeField):
        return end if is_end(name) else start
    if isinstance(f, models.DateField):
        return (end if is_end(name) else start).date()
    if isinstance(f, models.TimeField):
        return (end if is_end(name) else start).time()
    if isinstance(f, models.DurationField):
        return dt.timedelta(hours=3)
    if isinstance(f, models.BooleanField):
        bad = ("cancel", "full", "closed", "complete", "past", "archiv", "delet")
        return not any(k in name for k in bad)
    if isinstance(f, models.DecimalField):
        return 1
    if isinstance(f, models.FloatField):
        return 1.0
    if isinstance(f, models.IntegerField):
        if any(k in name for k in ("filled", "signed", "booked", "taken", "registered", "enrolled")):
            return 0
        return random.randint(5, 30)
    if isinstance(f, models.EmailField):
        return "volunteer%d@example.com" % i
    if isinstance(f, models.URLField):
        return "https://example.com/shift/%d" % i
    if isinstance(f, models.SlugField):
        return "shift-%d" % i
    if isinstance(f, (models.CharField, models.TextField)):
        if "title" in name or name in ("name", "shift_name", "event", "event_name"):
            s = TITLES[(i - 1) % len(TITLES)]
        elif any(k in name for k in ("desc", "detail", "summary", "about", "note", "instruction")):
            s = random.choice(DESCRIPTIONS)
        elif any(k in name for k in ("location", "venue", "address", "place", "where", "city")):
            s = random.choice(PLACES)
        elif any(k in name for k in ("categor", "cause", "type", "kind", "tag")):
            s = random.choice(CATEGORIES)
        elif any(k in name for k in ("organ", "host", "contact", "coordinator")):
            s = "Community Volunteers"
        elif "status" in name:
            s = "open"
        else:
            s = "Sample %s %d" % (name, i)
        if f.unique:
            s = "%s %d" % (s, i)
        if getattr(f, "max_length", None):
            s = s[: f.max_length]
        return s
    return None


def build(model, i, start, end, admin, depth=0):
    data = {}
    for f in model._meta.concrete_fields:
        if f.primary_key or getattr(f, "auto_now", False) or getattr(f, "auto_now_add", False):
            continue
        if f.remote_field is not None and getattr(f.remote_field, "parent_link", False):
            continue
        is_time = isinstance(f, (models.DateTimeField, models.DateField, models.TimeField))
        if f.has_default() and not is_time:
            continue
        data[f.name] = value_for(f, i, start, end, admin, depth)
    return data


class Command(BaseCommand):
    help = "Create sample shifts (skips if shifts already exist)."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=75)
        parser.add_argument("--force", action="store_true")

    def handle(self, *args, **opts):
        try:
            self.run(opts["count"], opts["force"])
        except Exception as exc:
            self.stderr.write("seed_shifts failed: %r" % (exc,))

    def run(self, count, force):
        if Shift.objects.exists() and not force:
            self.stdout.write("seed_shifts: shifts already exist, skipping")
            return
        random.seed(42)
        admin = get_admin()
        now = timezone.localtime(timezone.now()) if settings.USE_TZ else dt.datetime.now()
        made = 0
        first_error = None
        for i in range(1, count + 1):
            day = now + dt.timedelta(days=random.randint(1, 60))
            start = day.replace(hour=random.choice([8, 9, 10, 13, 15, 17]), minute=0, second=0, microsecond=0)
            end = start + dt.timedelta(hours=random.choice([2, 3, 4]))
            try:
                with transaction.atomic():
                    Shift.objects.create(**build(Shift, i, start, end, admin))
                made += 1
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        self.stdout.write("seed_shifts: created %d of %d shifts" % (made, count))
        if first_error is not None:
            self.stderr.write("seed_shifts first error: %r" % (first_error,))
