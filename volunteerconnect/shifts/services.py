"""Business rules. Every state change goes through here so that it is
(1) authorised on the server, (2) done inside a DB transaction with row locks,
and (3) written to the audit log, whether accepted or rejected.
"""
import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import (
    ACTIVE_STATUSES,
    APPROVED,
    WITHDRAWN,
    Announcement,
    Attendance,
    AuditLog,
    Shift,
    Signup,
    Volunteer,
)

log = logging.getLogger("shifts")


class DomainError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _forbid(message="You are not allowed to do that."):
    raise DomainError("forbidden", message)


def _audited(actor, action, target_type, target_id, op):
    """Run op() atomically. op returns (obj, old, new, result, detail).
    Rejected actions are logged too (outside the rolled-back transaction)."""
    try:
        with transaction.atomic():
            obj, old, new, result, detail = op()
            AuditLog.objects.create(
                actor=actor,
                action=action,
                target_type=target_type,
                target_id=getattr(obj, "pk", target_id),
                old_state=old,
                new_state=new,
                result=result,
                detail=detail[:240],
            )
            return obj
    except IntegrityError:
        # A race hit a DB constraint (e.g. duplicate active signup). Treat as safe rejection.
        err = DomainError("conflict", "Someone else changed this at the same moment. Please retry.")
    except DomainError as exc:
        err = exc
    AuditLog.objects.create(
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=target_id,
        result=AuditLog.REJECTED,
        detail=f"{err.code}: {err.message}"[:240],
    )
    log.info("rejected action=%s code=%s actor=%s", action, err.code, getattr(actor, "pk", None))
    raise err


def _check_can_join(shift):
    if shift.status != Shift.PUBLISHED:
        raise DomainError("not_open", "This shift is not open for signups.")
    if shift.end <= timezone.now():
        raise DomainError("ended", "This shift has already ended.")
    active = Signup.objects.filter(shift=shift, status__in=ACTIVE_STATUSES).count()
    if active >= shift.capacity:
        raise DomainError("full", "This shift is full.")


def _lock_shift(shift_id):
    shift = Shift.objects.select_for_update().filter(pk=shift_id).first()
    if shift is None:
        raise DomainError("not_found", "Shift not found.")
    return shift


# ---------------------------------------------------------------- volunteer actions
def request_signup(actor, shift_id):
    def op():
        shift = _lock_shift(shift_id)
        Volunteer.objects.select_for_update().get(pk=actor.pk)  # serialise this volunteer's signups
        existing = Signup.objects.filter(shift=shift, volunteer=actor, status__in=ACTIVE_STATUSES).first()
        if existing:  # idempotent: double-click / retry creates nothing new
            state = {"status": existing.status}
            return existing, state, state, AuditLog.NOOP, "duplicate signup ignored"
        _check_can_join(shift)
        signup = Signup.objects.create(shift=shift, volunteer=actor, status=APPROVED)
        return signup, {}, {"status": APPROVED, "shift": shift.pk}, AuditLog.ACCEPTED, ""

    return _audited(actor, "signup", "signup", None, op)


def withdraw_signup(actor, signup_id):
    def op():
        signup = Signup.objects.select_related("shift").filter(pk=signup_id).first()
        if signup is None:
            raise DomainError("not_found", "Signup not found.")
        _lock_shift(signup.shift_id)
        signup.refresh_from_db()
        if signup.volunteer_id != actor.pk and not actor.can_decide_for(signup.shift):
            _forbid()
        if signup.status not in ACTIVE_STATUSES:
            raise DomainError("invalid_transition", "This signup is no longer active.")
        old = {"status": signup.status}
        signup.status = WITHDRAWN
        signup.save(update_fields=["status", "updated_at"])
        return signup, old, {"status": WITHDRAWN}, AuditLog.ACCEPTED, ""

    return _audited(actor, "withdraw", "signup", signup_id, op)


def assign_volunteer(actor, shift_id, volunteer_id):
    """Organizer/zone lead puts a volunteer on a shift directly, subject to capacity."""

    def op():
        shift = _lock_shift(shift_id)
        if not actor.can_decide_for(shift):
            _forbid()
        volunteer = Volunteer.objects.select_for_update().filter(pk=volunteer_id, role=Volunteer.VOLUNTEER).first()
        if volunteer is None:
            raise DomainError("not_found", "Volunteer not found.")
        existing = Signup.objects.filter(shift=shift, volunteer=volunteer, status__in=ACTIVE_STATUSES).first()
        if existing:
            state = {"status": existing.status}
            return existing, state, state, AuditLog.NOOP, "volunteer already on this shift"
        _check_can_join(shift)
        signup = Signup.objects.create(shift=shift, volunteer=volunteer, status=APPROVED, decided_by=actor)
        return signup, {}, {"status": APPROVED, "volunteer": volunteer.pk}, AuditLog.ACCEPTED, "assigned"

    return _audited(actor, "assign", "signup", None, op)


def create_shift(actor, data):
    def op():
        if not actor.is_manager:
            _forbid("Only organizers can create shifts.")
        shift = Shift.objects.create(created_by=actor, **data)
        return shift, {}, {"status": shift.status, "capacity": shift.capacity}, AuditLog.ACCEPTED, shift.title

    return _audited(actor, "create_shift", "shift", None, op)


def update_capacity(actor, shift_id, new_capacity):
    """Capacity may drop below current registrations: nothing is deleted, history is kept,
    new signups are blocked, and the organizer sees 'over capacity' and resolves it."""

    def op():
        shift = _lock_shift(shift_id)
        if not actor.is_manager:
            _forbid("Only organizers can change capacity.")
        try:
            new_capacity_int = int(new_capacity)
        except (TypeError, ValueError):
            raise DomainError("invalid", "Capacity must be a whole number.")
        if not 1 <= new_capacity_int <= 500:
            raise DomainError("invalid", "Capacity must be between 1 and 500.")
        old = {"capacity": shift.capacity}
        shift.capacity = new_capacity_int
        shift.save(update_fields=["capacity", "updated_at"])
        active = Signup.objects.filter(shift=shift, status__in=ACTIVE_STATUSES).count()
        detail = f"over capacity by {active - new_capacity_int}" if active > new_capacity_int else ""
        return shift, old, {"capacity": new_capacity_int, "active": active}, AuditLog.ACCEPTED, detail

    return _audited(actor, "change_capacity", "shift", shift_id, op)


def set_shift_status(actor, shift_id, new_status):
    allowed = {Shift.DRAFT: {Shift.PUBLISHED}, Shift.PUBLISHED: {Shift.CANCELLED}}

    def op():
        shift = _lock_shift(shift_id)
        if not actor.is_manager:
            _forbid("Only organizers can publish or cancel shifts.")
        if new_status not in allowed.get(shift.status, set()):
            raise DomainError("invalid_transition", f"Cannot go from {shift.status} to {new_status}.")
        old = {"status": shift.status}
        shift.status = new_status
        shift.save(update_fields=["status", "updated_at"])
        return shift, old, {"status": new_status}, AuditLog.ACCEPTED, ""

    return _audited(actor, f"shift_{new_status}", "shift", shift_id, op)


def mark_attendance(actor, signup_id, present):
    def op():
        signup = Signup.objects.select_related("shift").filter(pk=signup_id).first()
        if signup is None:
            raise DomainError("not_found", "Signup not found.")
        _lock_shift(signup.shift_id)
        if not actor.can_decide_for(signup.shift):
            _forbid()
        signup.refresh_from_db()
        if signup.status != APPROVED:
            raise DomainError("invalid_transition", "Only approved volunteers can be marked.")
        record, _ = Attendance.objects.get_or_create(signup=signup, defaults={"marked_by": actor})
        old = {"present": record.present}
        record.present = bool(present)
        record.marked_by = actor
        record.save()
        return signup, old, {"present": record.present}, AuditLog.ACCEPTED, ""

    return _audited(actor, "attendance", "signup", signup_id, op)


def post_announcement(actor, shift_id, message):
    def op():
        shift = _lock_shift(shift_id)
        if not actor.can_decide_for(shift):
            _forbid()
        text = (message or "").strip()
        if not 1 <= len(text) <= 300:
            raise DomainError("invalid", "Announcement must be 1-300 characters.")
        note = Announcement.objects.create(shift=shift, zone=shift.zone, message=text, author=actor)
        return note, {}, {"shift": shift.pk}, AuditLog.ACCEPTED, text[:80]

    return _audited(actor, "announce", "announcement", shift_id, op)


def current_version():
    """Monotonic change counter for live updates: id of the newest audit entry."""
    last = AuditLog.objects.order_by("-id").values_list("id", flat=True).first()
    return last or 0
