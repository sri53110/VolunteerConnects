import logging
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import services
from .forms import RegisterForm, ShiftForm
from .models import (
    ACTIVE_STATUSES,
    Announcement,
    AuditLog,
    Event,
    Shift,
    Signup,
    Volunteer,
    Zone,
)
from .services import DomainError

log = logging.getLogger("shifts")


def profile_for(user):
    profile, _ = Volunteer.objects.get_or_create(
        user=user, defaults={"role": Volunteer.ADMIN if user.is_superuser else Volunteer.VOLUNTEER}
    )
    return profile


def _back(request, default):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return nxt
    return default


def _run(request, fn, ok_message, default_redirect):
    """Run a service call and translate DomainError into a message or a 403 page."""
    try:
        result = fn()
    except DomainError as exc:
        if exc.code == "forbidden":
            return render(request, "403.html", {"message": exc.message}, status=403)
        messages.error(request, exc.message)
    else:
        messages.success(request, ok_message(result) if callable(ok_message) else ok_message)
    return redirect(_back(request, default_redirect))


# ------------------------------------------------------------------ auth
def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect("dashboard")
    return render(request, "register.html", {"form": form})


# ------------------------------------------------------------------ dashboard + live
def _dashboard_context(request, profile):
    now = timezone.now()
    q = (request.GET.get("q") or "").strip()[:80]
    zone_id = request.GET.get("zone") or ""
    shifts_qs = Shift.objects.with_counts().select_related("zone", "event").filter(end__gt=now)
    if profile.is_staff_role:
        shifts_qs = shifts_qs.exclude(status=Shift.CANCELLED)
    else:
        shifts_qs = shifts_qs.filter(status=Shift.PUBLISHED)
    if q:
        shifts_qs = shifts_qs.filter(title__icontains=q)
    if zone_id.isdigit():
        shifts_qs = shifts_qs.filter(zone_id=int(zone_id))
    shifts = list(shifts_qs[:100])

    mine = {
        s.shift_id: s
        for s in Signup.objects.filter(volunteer=profile, status__in=ACTIVE_STATUSES, shift__in=[x.pk for x in shifts])
    }
    for shift in shifts:
        shift.my_signup = mine.get(shift.pk)
        shift.can_manage = profile.can_decide_for(shift)

    announcements = Announcement.objects.select_related("shift", "author__user")[:5]
    my_upcoming = (
        Signup.objects.filter(volunteer=profile, status__in=ACTIVE_STATUSES, shift__end__gt=now, shift__status=Shift.PUBLISHED)
        .select_related("shift")
        .order_by("shift__start")[:5]
    )
    return {
        "profile": profile,
        "shifts": shifts,
        "announcements": announcements,
        "my_upcoming": my_upcoming,
        "zones": Zone.objects.all(),
        "q": q,
        "zone_id": zone_id,
        "open_seats": sum(s.vacancies for s in shifts if s.status == Shift.PUBLISHED),
        "completed_events": Event.objects.filter(ends_on__lt=timezone.localdate()).count(),
        "version": services.current_version(),
        "now": timezone.localtime(now),
    }


@login_required
def dashboard(request):
    profile = profile_for(request.user)
    return render(request, "dashboard.html", _dashboard_context(request, profile))


@login_required
@require_GET
def live_shifts(request):
    """Polling endpoint. Returns only the version when nothing changed (cheap),
    otherwise the freshly rendered, permission-filtered HTML region."""
    profile = profile_for(request.user)
    version = services.current_version()
    payload = {"version": version, "server_time": timezone.localtime().strftime("%H:%M:%S")}
    if request.GET.get("since") == str(version):
        payload["changed"] = False
    else:
        ctx = _dashboard_context(request, profile)
        payload["changed"] = True
        payload["html"] = render_to_string("_live_region.html", ctx, request=request)
    response = JsonResponse(payload)
    response["Cache-Control"] = "no-store"
    return response


# ------------------------------------------------------------------ shifts
@login_required
def shift_detail(request, pk):
    profile = profile_for(request.user)
    shift = get_object_or_404(Shift.objects.with_counts().select_related("zone", "event"), pk=pk)
    if shift.status == Shift.DRAFT and not profile.is_staff_role:
        raise Http404
    can_manage = profile.can_decide_for(shift)
    signups = shift.signups.select_related("volunteer__user", "attendance").all()
    if not can_manage:
        signups = signups.filter(volunteer=profile)  # volunteers only see their own rows
    assignable = []
    if can_manage:
        taken = shift.signups.filter(status__in=ACTIVE_STATUSES).values_list("volunteer_id", flat=True)
        assignable = Volunteer.objects.filter(role=Volunteer.VOLUNTEER).exclude(pk__in=list(taken)).select_related("user")
    my_signup = shift.signups.filter(volunteer=profile, status__in=ACTIVE_STATUSES).first()
    ctx = {
        "profile": profile,
        "shift": shift,
        "signups": signups,
        "can_manage": can_manage,
        "is_manager": profile.is_manager,
        "assignable": assignable,
        "my_signup": my_signup,
        "announcements": shift.announcements.select_related("author__user")[:10],
        "history": AuditLog.objects.filter(target_type="shift", target_id=shift.pk)[:10] if can_manage else [],
    }
    return render(request, "shift_detail.html", ctx)


@login_required
def shift_create(request):
    profile = profile_for(request.user)
    if not profile.is_manager:
        return render(request, "403.html", {"message": "Only organizers can create shifts."}, status=403)
    form = ShiftForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            shift = services.create_shift(profile, form.cleaned_data)
        except DomainError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, "Shift created.")
            return redirect("shift_detail", pk=shift.pk)
    return render(request, "shift_form.html", {"form": form, "profile": profile})


@login_required
@require_POST
def signup_view(request, pk):
    profile = profile_for(request.user)
    return _run(request, lambda: services.request_signup(profile, pk), "You're in! Your signup is confirmed.", "dashboard")


@login_required
@require_POST
def withdraw_view(request, pk):
    profile = profile_for(request.user)
    return _run(request, lambda: services.withdraw_signup(profile, pk), "Signup withdrawn.", "dashboard")


@login_required
@require_POST
def assign_view(request, pk):
    profile = profile_for(request.user)
    vid = request.POST.get("volunteer", "")
    if not vid.isdigit():
        messages.error(request, "Choose a volunteer.")
        return redirect("shift_detail", pk=pk)
    return _run(request, lambda: services.assign_volunteer(profile, pk, int(vid)), "Volunteer assigned.",
                f"/shifts/{pk}/")


@login_required
@require_POST
def capacity_view(request, pk):
    profile = profile_for(request.user)
    return _run(request, lambda: services.update_capacity(profile, pk, request.POST.get("capacity")),
                "Capacity updated. History kept in the audit log.", f"/shifts/{pk}/")


@login_required
@require_POST
def status_view(request, pk):
    profile = profile_for(request.user)
    return _run(request, lambda: services.set_shift_status(profile, pk, request.POST.get("status", "")),
                "Shift status updated.", f"/shifts/{pk}/")


@login_required
@require_POST
def attendance_view(request, pk):
    profile = profile_for(request.user)
    present = request.POST.get("present") == "1"
    return _run(request, lambda: services.mark_attendance(profile, pk, present), "Attendance saved.", "dashboard")


@login_required
@require_POST
def announce_view(request, pk):
    profile = profile_for(request.user)
    return _run(request, lambda: services.post_announcement(profile, pk, request.POST.get("message")),
                "Announcement posted.", f"/shifts/{pk}/")


# ------------------------------------------------------------------ audit
@login_required
def audit_view(request):
    profile = profile_for(request.user)
    if not profile.is_manager:
        return render(request, "403.html", {"message": "Only organizers can read the audit history."}, status=403)
    qs = AuditLog.objects.select_related("actor__user")
    result = request.GET.get("result", "")
    action = request.GET.get("action", "")[:40]
    if result in (AuditLog.ACCEPTED, AuditLog.REJECTED, AuditLog.NOOP):
        qs = qs.filter(result=result)
    if action:
        qs = qs.filter(action=action)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "audit.html", {"page": page, "profile": profile, "result": result, "action": action,
                                          "actions": AuditLog.objects.order_by().values_list("action", flat=True).distinct()})
