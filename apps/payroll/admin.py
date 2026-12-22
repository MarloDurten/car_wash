from django.contrib import admin

from django.utils import timezone

from apps.accounts.admin_mixins import ReadOnlyAdminMixin

from .models import EmployeePayout, EmployeePayoutAccrualLine


class EmployeePayoutAccrualLineInline(ReadOnlyAdminMixin, admin.TabularInline):
    model = EmployeePayoutAccrualLine
    fk_name = "payout"
    extra = 0
    raw_id_fields = ("order",)


@admin.register(EmployeePayout)
class EmployeePayoutAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "payout_type",
        "employee",
        "amount",
        "paid_at",
        "is_voided",
        "recorded_by",
    )
    list_filter = ("payout_type", "is_voided", "paid_at")
    search_fields = ("comment", "employee__username")
    date_hierarchy = "paid_at"
    inlines = (EmployeePayoutAccrualLineInline,)
    # Ошибочную выплату можно только аннулировать; новая вносится в CRM.
    readonly_fields = (
        "employee",
        "payout_type",
        "amount",
        "paid_at",
        "recorded_by",
        "voided_at",
        "accrual_period_start",
        "accrual_period_end",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if "is_voided" in form.changed_data:
            obj.voided_at = timezone.now() if obj.is_voided else None
        super().save_model(request, obj, form, change)


@admin.register(EmployeePayoutAccrualLine)
class EmployeePayoutAccrualLineAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("id", "payout", "order", "share_kind", "amount")
    list_filter = ("share_kind",)
    raw_id_fields = ("payout", "order")
