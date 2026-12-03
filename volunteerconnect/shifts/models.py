from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Count, F, Q

PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"
WITHDRAWN = "withdrawn"
ACTIVE_STATUSES = (PENDING, APPROVED)  # these hold a seat


class Zone(models.Model):
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Volunteer(models.Model):
    VOLUNTEER = "volunteer"
    ZONE_LEAD = "zone_lead"
    ORGANIZER = "organizer"
    ADMIN = "admin"
    ROLE_CHOICES = [
        (VOLUNTEER, "Volunteer"),
        (ZONE_LEAD, "Zone lead"),
        (ORGANIZER, "Organizer"),
        (ADMIN, "Administrator"),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=VOLUNTEER)
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL, related_name="members")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["user__username"]

    def __str__(self):
        return f"{self.user.get_username()} ({self.role})"

    @property
    def name(self):
        return self.user.get_username()

    @property
    def is_manager(self):
        """Organizer or administrator: can manage shifts, capacity and announcements."""
        return self.role in (self.ORGANIZER, self.ADMIN)

    @property
    def is_staff_role(self):
        return self.role in (self.ORGANIZER, self.ADMIN, self.ZONE_LEAD)

    def can_decide_for(self, shift):
        """Approve/reject/assign/attendance rights for a given shift."""
        if self.is_manager:
            return True
        return self.role == self.ZONE_LEAD and self.zone_id is not None and self.zone_id == shift.zone_id


class Event(models.Model):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, max_length=500)
    starts_on = models.DateField()
    ends_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_on", "name"]
        constraints = [
            models.CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="event_end_not_before_start"),
        ]

    def __str__(self):
        return self.name


class ShiftQuerySet(models.QuerySet):
    def with_counts(self):
        return self.annotate(active_count=Count("signups", filter=Q(signups__status__in=ACTIVE_STATUSES)))


class Shift(models.Model):
    DRAFT = "draft"
    PUBLISHED = "published"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [(DRAFT, "Draft"), (PUBLISHED, "Published"), (CANCELLED, "Cancelled")]

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="shifts")
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, related_name="shifts")
    title = models.CharField(max_length=120)
    start = models.DateTimeField()
    end = models.DateTimeField()
    capacity = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(500)])
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=DRAFT)
    created_by = models.ForeignKey(Volunteer, null=True, on_delete=models.SET_NULL, related_name="created_shifts")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ShiftQuerySet.as_manager()

    class Meta:
        ordering = ["start", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(end__gt=F("start")), name="shift_end_after_start"),
            models.CheckConstraint(condition=Q(capacity__gte=1), name="shift_capacity_positive"),
        ]
        indexes = [models.Index(fields=["start", "end"])]

    def __str__(self):
        return f"{self.title} ({self.start:%Y-%m-%d %H:%M})"

    @property
    def active_total(self):
        if hasattr(self, "active_count"):
            return self.active_count
        return self.signups.filter(status__in=ACTIVE_STATUSES).count()

    @property
    def vacancies(self):
        return max(0, self.capacity - self.active_total)

    @property
    def overbooked_by(self):
        return max(0, self.active_total - self.capacity)


class Signup(models.Model):
    STATUS_CHOICES = [
        (PENDING, "Pending approval"),
        (APPROVED, "Approved"),
        (REJECTED, "Rejected"),
        (WITHDRAWN, "Withdrawn"),
    ]

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="signups")
    volunteer = models.ForeignKey(Volunteer, on_delete=models.CASCADE, related_name="signups")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=APPROVED)
    decided_by = models.ForeignKey(Volunteer, null=True, blank=True, on_delete=models.SET_NULL, related_name="decisions")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            # DB-level guard: one ACTIVE signup per volunteer per shift, even under races.
            models.UniqueConstraint(
                fields=["shift", "volunteer"],
                condition=Q(status__in=ACTIVE_STATUSES),
                name="unique_active_signup_per_shift",
            ),
        ]

    def __str__(self):
        return f"{self.volunteer} -> {self.shift_id} [{self.status}]"

    @property
    def is_active(self):
        return self.status in ACTIVE_STATUSES


class Attendance(models.Model):
    signup = models.OneToOneField(Signup, on_delete=models.CASCADE, related_name="attendance")
    present = models.BooleanField(default=False)
    marked_by = models.ForeignKey(Volunteer, null=True, on_delete=models.SET_NULL)
    marked_at = models.DateTimeField(auto_now=True)


class Announcement(models.Model):
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.CASCADE, related_name="announcements")
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL)
    message = models.CharField(max_length=300)
    author = models.ForeignKey(Volunteer, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class AuditLog(models.Model):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NOOP = "noop"

    actor = models.ForeignKey(Volunteer, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries")
    action = models.CharField(max_length=40)
    target_type = models.CharField(max_length=40)
    target_id = models.PositiveBigIntegerField(null=True, blank=True)
    old_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)
    result = models.CharField(max_length=10)
    detail = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["action"]), models.Index(fields=["result"])]

    def __str__(self):
        return f"#{self.pk} {self.action} {self.result}"
