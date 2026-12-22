from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import Group

from .admin_mixins import ReadOnlyAdminMixin
from .models import Role, User


# Права зависят от должности, группы Django не используются.
admin.site.unregister(Group)


@admin.register(Role)
class RoleAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    # Названия ролей зашиты в права доступа, менять их нельзя.
    list_display = ("id", "name")
    search_fields = ("name",)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "is_active")
    list_filter = ("is_active", "role")
    search_fields = ("username", "email", "first_name", "last_name")
    ordering = ("username",)

    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Персональные данные", {"fields": ("first_name", "last_name", "email")}),
        ("Должность", {"fields": ("role",)}),
        (
            "Доступ",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                ),
            },
        ),
        ("Важные даты", {"fields": ("last_login", "date_joined", "created_at")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "username",
                    "password1",
                    "password2",
                    "role",
                    "is_staff",
                    "is_superuser",
                ),
            },
        ),
    )

    readonly_fields = ("last_login", "date_joined", "created_at")

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "is_active":
            field.label = "Работает"
            field.help_text = "Снимите галочку у уволенного: он не сможет войти, а его заказы останутся."
        elif db_field.name == "is_staff":
            field.label = "Может открывать «Настройки»"
            field.help_text = "Менеджеру и мойщику не нужно."
        elif db_field.name == "is_superuser":
            field.label = "Полный доступ"
            field.help_text = "Только для владельца."
        return field

    def has_delete_permission(self, request, obj=None):
        # На сотрудника ссылаются заказы и выплаты: уволенному снимают «Активный».
        return False
