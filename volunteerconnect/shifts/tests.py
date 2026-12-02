import threading
from datetime import timedelta
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import ACTIVE_STATUSES, APPROVED, WITHDRAWN, AuditLog, Event, Shift, Signup, Volunteer, Zone
from .services import DomainError

User = get_user_model()


def make_person(name, role=Volunteer.VOLUNTEER, zone=None):
    user = User.objects.create_user(name)  # unusable password; tests use force_login
    return Volunteer.objects.create(user=user, role=role, zone=zone)


class Base(TestCase):
    def setUp(self):
        self.north = Zone.objects.create(name="North")
        self.south = Zone.objects.create(name="South")
        self.event = Event.objects.create(name="Cleanup", starts_on=timezone.localdate(),
                                          ends_on=timezone.localdate() + timedelta(days=2))
        self.organizer = make_person("org", Volunteer.ORGANIZER)
        self.lead_n = make_person("lead_n", Volunteer.ZONE_LEAD, self.north)
        self.lead_s = make_person("lead_s", Volunteer.ZONE_LEAD, self.south)
        self.v1 = make_person("v1", zone=self.north)
        self.v2 = make_person("v2", zone=self.north)
        self.base = timezone.now() + timedelta(days=1)

    def shift(self, start_h=0, end_h=3, capacity=2, zone=None, status=Shift.PUBLISHED, title="S"):
        return Shift.objects.create(
            event=self.event, zone=zone or self.north, title=title, capacity=capacity, status=status,
            start=self.base + timedelta(hours=start_h), end=self.base + timedelta(hours=end_h),
            created_by=self.organizer,
        )

    def client_for(self, person, **kw):
        c = Client(**kw)
        c.force_login(person.user)
        return c


class RuleTests(Base):
    def test_01_signup_is_immediately_approved_and_audited(self):
        s = self.shift()
        signup = services.request_signup(self.v1, s.pk)
        self.assertEqual(signup.status, APPROVED)
        entry = AuditLog.objects.first()
        self.assertEqual((entry.action, entry.result, entry.actor), ("signup", "accepted", self.v1))
        self.assertEqual(entry.new_state["status"], APPROVED)

    def test_02_duplicate_signup_is_idempotent(self):
        s = self.shift()
        services.request_signup(self.v1, s.pk)
        services.request_signup(self.v1, s.pk)
        self.assertEqual(Signup.objects.filter(shift=s).count(), 1)
        self.assertEqual(AuditLog.objects.first().result, AuditLog.NOOP)

    def test_03_last_seat_only_one_wins(self):
        s = self.shift(capacity=1)
        services.request_signup(self.v1, s.pk)
        with self.assertRaises(DomainError) as ctx:
            services.request_signup(self.v2, s.pk)
        self.assertEqual(ctx.exception.code, "full")
        self.assertEqual(Signup.objects.filter(shift=s, status__in=ACTIVE_STATUSES).count(), 1)

    def test_04_volunteer_can_join_overlapping_events(self):
        a = self.shift(0, 3, title="A")
        other_event = Event.objects.create(
            name="Food drive",
            starts_on=self.event.starts_on,
            ends_on=self.event.ends_on,
        )
        b = Shift.objects.create(
            event=other_event, zone=self.south, title="B", capacity=2, status=Shift.PUBLISHED,
            start=self.base + timedelta(hours=2), end=self.base + timedelta(hours=5), created_by=self.organizer,
        )
        first = services.request_signup(self.v1, a.pk)
        second = services.request_signup(self.v1, b.pk)
        self.assertEqual((first.status, second.status), (APPROVED, APPROVED))
        self.assertEqual(Signup.objects.filter(volunteer=self.v1, status__in=ACTIVE_STATUSES).count(), 2)

    def test_05_back_to_back_shifts_are_allowed(self):
        a = self.shift(0, 3, title="A")
        b = self.shift(3, 6, title="B")
        services.request_signup(self.v1, a.pk)
        services.request_signup(self.v1, b.pk)
        self.assertEqual(Signup.objects.filter(volunteer=self.v1).count(), 2)

    def test_06_withdraw_frees_the_seat(self):
        s = self.shift(capacity=1)
        signup = services.request_signup(self.v1, s.pk)
        services.withdraw_signup(self.v1, signup.pk)
        services.request_signup(self.v2, s.pk)
        signup.refresh_from_db()
        self.assertEqual(signup.status, WITHDRAWN)

    def test_07_cannot_withdraw_someone_elses_signup(self):
        s = self.shift()
        signup = services.request_signup(self.v1, s.pk)
        with self.assertRaises(DomainError) as ctx:
            services.withdraw_signup(self.v2, signup.pk)
        self.assertEqual(ctx.exception.code, "forbidden")

    def test_08_capacity_reduction_keeps_history_and_blocks_new(self):
        s = self.shift(capacity=3)
        services.request_signup(self.v1, s.pk)
        services.request_signup(self.v2, s.pk)
        services.update_capacity(self.organizer, s.pk, 1)
        s = Shift.objects.with_counts().get(pk=s.pk)
        self.assertEqual(Signup.objects.filter(shift=s).count(), 2)  # nothing deleted
        self.assertEqual(s.overbooked_by, 1)
        entry = AuditLog.objects.filter(action="change_capacity").first()
        self.assertEqual((entry.old_state["capacity"], entry.new_state["capacity"]), (3, 1))
        v3 = make_person("v3")
        with self.assertRaises(DomainError):
            services.request_signup(v3, s.pk)

    def test_09_assign_allows_overlapping_shift(self):
        a = self.shift(0, 3, capacity=2, title="A")
        b = self.shift(1, 4, capacity=2, title="B")
        services.request_signup(self.v1, a.pk)
        assigned = services.assign_volunteer(self.lead_n, b.pk, self.v1.pk)
        self.assertEqual(assigned.status, APPROVED)
        self.assertEqual(Signup.objects.filter(volunteer=self.v1, status__in=ACTIVE_STATUSES).count(), 2)

    def test_12_db_constraint_blocks_end_before_start(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Shift.objects.create(event=self.event, zone=self.north, title="bad", capacity=1,
                                 start=self.base, end=self.base - timedelta(hours=1))

    def test_13_db_constraint_blocks_duplicate_active_signup(self):
        s = self.shift()
        Signup.objects.create(shift=s, volunteer=self.v1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Signup.objects.create(shift=s, volunteer=self.v1)

class WebTests(Base):
    def test_15_login_required(self):
        c = Client()
        self.assertEqual(c.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(c.get(reverse("live_shifts")).status_code, 302)

    def test_16_volunteer_cannot_create_shift_by_direct_url(self):
        c = self.client_for(self.v1)
        self.assertEqual(c.get(reverse("shift_create")).status_code, 403)
        self.assertEqual(c.get(reverse("audit")).status_code, 403)

    def test_manager_dashboard_has_no_approval_queue(self):
        response = self.client_for(self.organizer).get(reverse("dashboard"))
        self.assertNotContains(response, "Awaiting approval")
        self.assertNotContains(response, "Pending approvals")

    def test_volunteer_join_is_confirmed_immediately(self):
        shift = self.shift()
        response = self.client_for(self.v1).post(reverse("signup", args=[shift.pk]), follow=True)

        signup = Signup.objects.get(shift=shift, volunteer=self.v1)
        self.assertEqual(signup.status, APPROVED)
        self.assertContains(response, "You're in! Your signup is confirmed.")

    def test_18_csrf_is_enforced(self):
        s = self.shift()
        c = self.client_for(self.v1, enforce_csrf_checks=True)
        self.assertEqual(c.post(reverse("signup", args=[s.pk])).status_code, 403)
        self.assertEqual(Signup.objects.count(), 0)

    def test_19_draft_shift_hidden_from_volunteer(self):
        s = self.shift(status=Shift.DRAFT)
        self.assertEqual(self.client_for(self.v1).get(reverse("shift_detail", args=[s.pk])).status_code, 404)
        self.assertEqual(self.client_for(self.organizer).get(reverse("shift_detail", args=[s.pk])).status_code, 200)

    def test_20_live_endpoint_reports_changes_and_stale_version(self):
        s = self.shift(capacity=2, title="Live shift")
        c = self.client_for(self.v1)
        first = c.get(reverse("live_shifts")).json()
        self.assertTrue(first["changed"])
        same = c.get(reverse("live_shifts"), {"since": first["version"]}).json()
        self.assertFalse(same["changed"])
        services.request_signup(self.v2, s.pk)  # another user acts
        after = c.get(reverse("live_shifts"), {"since": first["version"]}).json()
        self.assertTrue(after["changed"])
        self.assertGreater(after["version"], first["version"])
        self.assertIn("Live shift", after["html"])

    def test_dashboard_counts_completed_events(self):
        self.event.starts_on = timezone.localdate() - timedelta(days=2)
        self.event.ends_on = timezone.localdate() - timedelta(days=1)
        self.event.save(update_fields=["starts_on", "ends_on"])
        Event.objects.create(
            name="Ongoing event",
            starts_on=timezone.localdate(),
            ends_on=timezone.localdate(),
        )

        response = self.client_for(self.v1).get(reverse("dashboard"))

        self.assertContains(response, ">1</span>Events completed")

    def test_21_volunteer_sees_only_own_signup_rows(self):
        s = self.shift(capacity=3)
        services.request_signup(self.v1, s.pk)
        services.request_signup(self.v2, s.pk)
        html = self.client_for(self.v1).get(reverse("shift_detail", args=[s.pk])).content.decode()
        self.assertIn("v1", html)
        self.assertNotIn(">v2<", html)

    def test_22_register_creates_lowest_role(self):
        c = Client()
        resp = c.post(reverse("register"), {"username": "newbie", "password1": "Str0ng-Pass-9!x", "password2": "Str0ng-Pass-9!x"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(User.objects.get(username="newbie").profile.role, Volunteer.VOLUNTEER)


@skipUnless(connection.vendor == "postgresql", "True parallel row-lock test needs PostgreSQL")
class ConcurrencyTests(TransactionTestCase):
    """Run with POSTGRES_DB set. Two threads race for the last seat; exactly one must win."""

    def test_simultaneous_last_seat(self):
        zone = Zone.objects.create(name="Z")
        event = Event.objects.create(name="E", starts_on=timezone.localdate(), ends_on=timezone.localdate())
        org = make_person("o", Volunteer.ORGANIZER)
        shift = Shift.objects.create(event=event, zone=zone, title="T", capacity=1, status=Shift.PUBLISHED,
                                     start=timezone.now() + timedelta(days=1), end=timezone.now() + timedelta(days=1, hours=2),
                                     created_by=org)
        people = [make_person(f"c{i}") for i in range(4)]
        results, barrier = [], threading.Barrier(len(people))

        def worker(person):
            from django.db import connection as conn
            try:
                barrier.wait()
                services.request_signup(person, shift.pk)
                results.append("ok")
            except DomainError:
                results.append("rejected")
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(p,)) for p in people]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(Signup.objects.filter(shift=shift, status__in=ACTIVE_STATUSES).count(), 1)
