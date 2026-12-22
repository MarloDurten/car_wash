from django.contrib import admin

from apps.accounts.admin_mixins import ReadOnlyAdminMixin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("id", "order", "amount", "payment_type", "payment_method", "is_voided", "paid_at")
    list_filter = ("is_advance", "is_voided", "payment_type")
    autocomplete_fields = ("order",)
