from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.Model):
    name = models.CharField("Название", max_length=50, unique=True)

    class Meta:
        managed = False
        db_table = "roles"
        verbose_name = "Роль"
        verbose_name_plural = "Роли"

    def __str__(self) -> str:
        from apps.accounts.rbac import ROLE_LABELS

        return ROLE_LABELS.get(self.name, self.name)


class User(AbstractUser):
    """Пользователь CRM; таблица `users` из схемы БД + поля Django для аутентификации."""

    first_name = models.CharField("Имя", max_length=150, blank=True)
    last_name = models.CharField("Фамилия", max_length=150, blank=True)
    email = models.EmailField("Email", blank=True)
    username = models.CharField("Логин", max_length=100, unique=True)
    role = models.ForeignKey(
        Role,
        verbose_name="Должность",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="role_id",
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True, db_column="created_at")

    class Meta:
        managed = False
        db_table = "users"
        verbose_name = "Сотрудник"
        verbose_name_plural = "Сотрудники"

    def __str__(self) -> str:
        return self.username
