from django.contrib import admin

from .models import Car, Client


class CarInline(admin.TabularInline):
    model = Car
    extra = 0


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone", "client_type", "created_at")
    search_fields = ("full_name", "phone")
    inlines = [CarInline]


@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    list_display = ("license_plate", "model", "owner")
    search_fields = ("license_plate", "model")
    list_filter = ("category",)
