from django.contrib import admin

from apps.accounts.admin_mixins import ReadOnlyAdminMixin

from .models import ShiftAttendance, WorkShift


class ShiftAttendanceInline(ReadOnlyAdminMixin, admin.TabularInline):
    model = ShiftAttendance
    extra = 0
    raw_id_fields = ("user",)


@admin.register(WorkShift)
class WorkShiftAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "id",
        "status",
        "business_date",
        "opened_at",
        "opened_by",
        "expected_revenue",
        "actual_cash",
        "variance",
    )
    list_filter = ("status", "business_date")
    readonly_fields = (
        "opened_at",
        "closed_at",
        "expected_revenue",
        "variance",
    )
    inlines = (ShiftAttendanceInline,)


@admin.register(ShiftAttendance)
class ShiftAttendanceAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("id", "shift", "user", "role_at_shift", "present")
    list_filter = ("role_at_shift", "present")
    raw_id_fields = ("shift", "user")
