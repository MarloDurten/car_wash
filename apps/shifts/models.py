from django.conf import settings
from django.db import models
from django.utils import timezone


class WorkShift(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Открыта"
        CLOSED = "closed", "Закрыта"

    status = models.CharField(
        "Статус",
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
    )
    opened_at = models.DateTimeField("Открыта", default=timezone.now, db_column="opened_at")
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто открыл",
        on_delete=models.DO_NOTHING,
        db_column="opened_by_id",
        related_name="shifts_opened",
    )
    closed_at = models.DateTimeField("Закрыта", null=True, blank=True, db_column="closed_at")
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто закрыл",
        null=True,
        blank=True,
        on_delete=models.DO_NOTHING,
        db_column="closed_by_id",
        related_name="shifts_closed",
    )
    business_date = models.DateField("Рабочий день", db_column="business_date")
    expected_revenue = models.DecimalField(
        "Выручка",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="expected_revenue",
    )
    expected_cash = models.DecimalField(
        "Должно быть в кассе",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="expected_cash",
    )
    actual_cash = models.DecimalField(
        "Посчитали в кассе",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="actual_cash",
    )
    variance = models.DecimalField(
        "Расхождение",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="variance",
    )
    close_comment = models.TextField("Комментарий при закрытии", blank=True, default="")

    class Meta:
        managed = False
        db_table = "work_shifts"
        verbose_name = "Смена"
        verbose_name_plural = "Смены"

    def __str__(self) -> str:
        return f"Смена №{self.pk} ({self.get_status_display()})"


class ShiftAttendance(models.Model):
    class RoleAtShift(models.TextChoices):
        MANAGER = "manager", "Менеджер"
        WASHER = "washer", "Мойщик"

    shift = models.ForeignKey(
        WorkShift,
        verbose_name="Смена",
        on_delete=models.DO_NOTHING,
        db_column="shift_id",
        related_name="attendance",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Сотрудник",
        on_delete=models.DO_NOTHING,
        db_column="user_id",
        related_name="shift_attendance_records",
    )
    role_at_shift = models.CharField(
        "Роль на смене",
        max_length=20,
        choices=RoleAtShift.choices,
    )
    present = models.BooleanField("Присутствует", default=True)

    class Meta:
        managed = False
        db_table = "shift_attendance"
        verbose_name = "Присутствие на смене"
        verbose_name_plural = "Присутствие на смене"

    def __str__(self) -> str:
        return f"shift={self.shift_id} user={self.user_id} ({self.role_at_shift})"


class CashOperation(models.Model):
    class Type(models.TextChoices):
        OPENING = "opening", "Размен на начало смены"
        DEPOSIT = "deposit", "Положили в кассу"
        WITHDRAWAL = "withdrawal", "Забрали выручку"
        EXPENSE = "expense", "Расход из кассы"

    shift = models.ForeignKey(WorkShift, on_delete=models.DO_NOTHING, db_column="shift_id", related_name="cash_operations")
    operation_type = models.CharField(max_length=20, choices=Type.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    comment = models.TextField(blank=True, default="")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.DO_NOTHING, db_column="recorded_by_id", related_name="+")
    occurred_at = models.DateTimeField(auto_now_add=True, db_column="occurred_at")
    is_voided = models.BooleanField(default=False, db_column="is_voided")

    class Meta:
        managed = False
        db_table = "cash_operations"
