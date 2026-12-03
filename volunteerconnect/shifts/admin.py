from django.contrib import admin

from .models import Announcement, Attendance, AuditLog, Event, Shift, Signup, Volunteer, Zone

admin.site.register(Zone)
admin.site.register(Event)
admin.site.register(Volunteer)
admin.site.register(Announcement)
admin.site.register(Attendance)


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ("title", "zone", "start", "end", "capacity", "status")
    list_filter = ("status", "zone")


@admin.register(Signup)
class SignupAdmin(admin.ModelAdmin):
    list_display = ("shift", "volunteer", "status", "created_at")
    list_filter = ("status",)
    readonly_fields = ("shift", "volunteer", "status", "decided_by", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Read-only: the audit trail must not be edited."""

    list_display = ("id", "created_at", "actor", "action", "result", "detail")
    list_filter = ("result", "action")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
