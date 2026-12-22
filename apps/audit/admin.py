from django.contrib import admin

from apps.accounts.admin_mixins import ReadOnlyAdminMixin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "id",
        "table_name",
        "record_id",
        "action",
        "changed_by",
        "changed_at",
    )
    list_filter = ("table_name", "action")
    search_fields = ("comment",)
    readonly_fields = (
        "table_name",
        "record_id",
        "action",
        "old_values",
        "new_values",
        "changed_by",
        "comment",
        "changed_at",
    )
