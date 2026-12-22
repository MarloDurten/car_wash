"""
Схема БД задаётся SQL (docker/init); модели unmanaged для ORM и админки.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.orders.models import Order


class EmployeePayoutQuerySet(models.QuerySet):
    def for_analytics(self):
        return self.filter(is_voided=False)


class EmployeePayout(models.Model):
    """Факт выплаты сотруднику: аванс или зарплата из начислений по работе."""

    class PayoutType(models.TextChoices):
        ADVANCE = "advance", "Аванс"
        PAYROLL = "payroll", "Зарплата"

    employee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Сотрудник",
        on_delete=models.DO_NOTHING,
        db_column="employee_id",
        related_name="payroll_payouts_received",
    )
    payout_type = models.CharField(
        "Тип выплаты",
        max_length=20,
        choices=PayoutType.choices,
    )
    amount = models.DecimalField("Сумма", max_digits=12, decimal_places=2)
    paid_at = models.DateTimeField(
        "Дата выплаты",
        db_column="paid_at",
        default=timezone.now,
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто внёс запись",
        null=True,
        blank=True,
        on_delete=models.DO_NOTHING,
        db_column="recorded_by_id",
        related_name="payroll_payouts_recorded",
    )
    comment = models.TextField("Комментарий", blank=True, default="")
    is_voided = models.BooleanField("Аннулирована", default=False, db_column="is_voided")
    voided_at = models.DateTimeField("Дата аннулирования", null=True, blank=True, db_column="voided_at")
    accrual_period_start = models.DateField(
        "Начало периода начислений",
        null=True,
        blank=True,
        db_column="accrual_period_start",
    )
    accrual_period_end = models.DateField(
        "Конец периода начислений",
        null=True,
        blank=True,
        db_column="accrual_period_end",
    )
    created_at = models.DateTimeField("Создана запись", auto_now_add=True, db_column="created_at")

    objects = EmployeePayoutQuerySet.as_manager()

    class Meta:
        managed = False
        db_table = "employee_payouts"
        verbose_name = "Выплата сотруднику"
        verbose_name_plural = "Выплаты сотрудникам"

    def __str__(self) -> str:
        return f"#{self.pk} {self.get_payout_type_display()} {self.amount} → {self.employee_id}"


class EmployeePayoutAccrualLine(models.Model):
    """Строка зарплаты, привязанная к заказу (доля мойщика или менеджера)."""

    class ShareKind(models.TextChoices):
        WASHER = "washer", "Мойщик"
        MANAGER = "manager", "Менеджер"

    payout = models.ForeignKey(
        EmployeePayout,
        verbose_name="Выплата",
        on_delete=models.DO_NOTHING,
        db_column="payout_id",
        related_name="accrual_lines",
    )
    order = models.ForeignKey(
        Order,
        verbose_name="Заказ",
        on_delete=models.DO_NOTHING,
        db_column="order_id",
        related_name="employee_payout_accrual_lines",
    )
    share_kind = models.CharField("Вид доли", max_length=20, choices=ShareKind.choices)
    amount = models.DecimalField("Сумма по заказу", max_digits=12, decimal_places=2)

    class Meta:
        managed = False
        db_table = "employee_payout_accrual_lines"
        verbose_name = "Оплаченный заказ"
        verbose_name_plural = "Какие заказы оплачены"

    def __str__(self) -> str:
        return f"payout={self.payout_id} order={self.order_id} {self.share_kind} {self.amount}"
