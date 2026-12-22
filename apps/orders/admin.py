from django.contrib import admin

from apps.accounts.admin_mixins import ReadOnlyAdminMixin

from .models import Order


@admin.register(Order)
class OrderAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "id",
        "status",
        "client",
        "car",
        "box",
        "manager",
        "created_at",
        "updated_at",
    )
    list_filter = ("status", "box", "created_at")
    search_fields = ("comment", "client__full_name", "car__license_plate")
    autocomplete_fields = ("client", "car", "box", "manager", "discount")
