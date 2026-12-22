from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.payment_analytics import payment_type_breakdown
from apps.accounts.rbac import ROLE_WASHER, can_manage_orders, has_crm_access, is_washer
from apps.audit.models import AuditLog
from apps.orders.models import Order
from apps.payments.models import Payment

from .notifications import send_shift_report
from .models import CashOperation, ShiftAttendance, WorkShift
from .rbac import can_open_close_shift

if TYPE_CHECKING:
    from apps.accounts.models import User as UserType


class ShiftService:
    @staticmethod
    def get_open_shift() -> WorkShift | None:
        return (
            WorkShift.objects.filter(status=WorkShift.Status.OPEN)
            .select_related("opened_by")
            .prefetch_related("attendance__user")
            .first()
        )

    @staticmethod
    def revenue_period_end(shift: WorkShift) -> timezone.datetime:
        if shift.status == WorkShift.Status.CLOSED and shift.closed_at:
            return shift.closed_at
        return timezone.now()

    @staticmethod
    def expected_revenue_for_shift(shift: WorkShift) -> Decimal:
        end = ShiftService.revenue_period_end(shift)
        total = (
            Payment.for_revenue()
            .filter(
                order__shift_id=shift.pk,
                paid_at__gte=shift.opened_at,
                paid_at__lte=end,
            )
            .aggregate(t=Sum("amount"))["t"]
        )
        return Decimal(str(total or 0)).quantize(Decimal("0.01"))

    @staticmethod
    def expected_cash_for_shift(shift: WorkShift) -> Decimal:
        """Наличные оплаты смены — единственная сопоставимая база для кассы."""
        end = ShiftService.revenue_period_end(shift)
        total = (
            Payment.for_revenue()
            .filter(
                order__shift_id=shift.pk,
                payment_type="cash",
                paid_at__gte=shift.opened_at,
                paid_at__lte=end,
            )
            .aggregate(t=Sum("amount"))["t"]
        )
        payments_cash = Decimal(str(total or 0))
        operation_total = Decimal("0")
        for row in CashOperation.objects.filter(shift_id=shift.pk, is_voided=False).values(
            "operation_type"
        ).annotate(total=Sum("amount")):
            sign = Decimal("1") if row["operation_type"] in {
                CashOperation.Type.OPENING, CashOperation.Type.DEPOSIT
            } else Decimal("-1")
            operation_total += sign * Decimal(str(row["total"] or 0))
        return (payments_cash + operation_total).quantize(Decimal("0.01"))

    @staticmethod
    @transaction.atomic
    def record_cash_operation(*, shift: WorkShift, user, operation_type: str, amount: Decimal, comment: str) -> CashOperation:
        if not can_open_close_shift(user):
            raise ValidationError("У вас нет прав записывать операции с кассой.")
        locked = WorkShift.objects.select_for_update().get(pk=shift.pk)
        if locked.status != WorkShift.Status.OPEN:
            raise ValidationError("Записать операцию с кассой можно только в открытую смену.")
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
        if amount <= 0:
            raise ValidationError("Сумма должна быть больше нуля.")
        if operation_type not in CashOperation.Type.values:
            raise ValidationError("Выберите, что сделали с наличными.")
        if len((comment or "").strip()) < 3:
            raise ValidationError("Напишите комментарий.")
        return CashOperation.objects.create(
            shift=locked, operation_type=operation_type, amount=amount,
            comment=comment.strip(), recorded_by=user,
        )

    @staticmethod
    def count_ready_for_payment(shift: WorkShift | None = None) -> int:
        qs = Order.objects.filter(status=Order.Status.READY_FOR_PAYMENT)
        if shift is not None:
            qs = qs.filter(shift_id=shift.pk)
        return qs.count()

    @staticmethod
    def count_unfinished(shift: WorkShift) -> int:
        """Заказы смены, которые ещё не закрыты, не отменены и не возвращены."""
        return Order.objects.filter(
            shift_id=shift.pk, status__in=Order.UNFINISHED_STATUSES
        ).count()

    @staticmethod
    def carry_over_unfinished_orders(*, shift: WorkShift, user: UserType) -> int:
        """
        Переносит незавершённые заказы прошлых смен в новую смену.
        Без переноса их нельзя оплатить: оплата принимается только в открытой смене.
        """
        orders = list(
            Order.objects.select_for_update()
            .filter(status__in=Order.UNFINISHED_STATUSES)
            .exclude(shift_id=shift.pk)
            .order_by("pk")
        )
        for order in orders:
            old_shift_id = order.shift_id
            # update() не трогает updated_at: видно, сколько заказ реально ждёт.
            Order.objects.filter(pk=order.pk).update(shift_id=shift.pk)
            AuditLog.objects.create(
                table_name="orders",
                record_id=order.pk,
                action="UPDATE",
                old_values={"shift_id": old_shift_id},
                new_values={"shift_id": shift.pk},
                changed_by=user,
                comment=f"Незавершённый заказ перенесён в смену №{shift.pk}",
            )
        return len(orders)

    @staticmethod
    @transaction.atomic
    def add_attendance(*, shift: WorkShift, user: UserType, employee: UserType) -> ShiftAttendance:
        if not can_open_close_shift(user):
            raise ValidationError("Недостаточно прав для изменения состава смены.")
        locked = WorkShift.objects.select_for_update().get(pk=shift.pk)
        if locked.status != WorkShift.Status.OPEN:
            raise ValidationError("Состав можно менять только у открытой смены.")
        if not employee.is_active or not has_crm_access(employee):
            raise ValidationError("У сотрудника нет доступа к программе.")
        if ShiftAttendance.objects.filter(shift_id=locked.pk, user_id=employee.pk).exists():
            raise ValidationError("Сотрудник уже в составе смены.")
        role = (
            ShiftAttendance.RoleAtShift.WASHER
            if is_washer(employee)
            else ShiftAttendance.RoleAtShift.MANAGER
        )
        return ShiftAttendance.objects.create(
            shift=locked, user=employee, role_at_shift=role, present=True
        )

    @staticmethod
    @transaction.atomic
    def open_shift(
        *,
        user: UserType,
        washer_ids: list[int],
        manager_present: bool = True,
    ) -> WorkShift:
        if not can_open_close_shift(user):
            raise ValidationError("Недостаточно прав для открытия смены.")
        if ShiftService.get_open_shift() is not None:
            raise ValidationError("Уже есть открытая смена. Сначала закройте её.")

        if not manager_present:
            raise ValidationError("Отметьте, что вы сегодня работаете.")

        now = timezone.localtime()
        shift = WorkShift.objects.create(
            status=WorkShift.Status.OPEN,
            opened_by=user,
            business_date=now.date(),
            opened_at=now,
        )

        ShiftAttendance.objects.create(
            shift=shift,
            user=user,
            role_at_shift=ShiftAttendance.RoleAtShift.MANAGER,
            present=True,
        )

        valid_washer_ids = set(
            User.objects.filter(
                is_active=True,
                role__name=ROLE_WASHER,
                pk__in=washer_ids,
            ).values_list("pk", flat=True)
        )
        for wid in valid_washer_ids:
            ShiftAttendance.objects.create(
                shift=shift,
                user_id=wid,
                role_at_shift=ShiftAttendance.RoleAtShift.WASHER,
                present=True,
            )

        shift.carried_over_count = ShiftService.carry_over_unfinished_orders(
            shift=shift, user=user
        )
        return shift

    @staticmethod
    @transaction.atomic
    def close_shift(
        *,
        shift: WorkShift,
        user: UserType,
        actual_cash: Decimal,
        comment: str = "",
    ) -> WorkShift:
        if not can_open_close_shift(user):
            raise ValidationError("Недостаточно прав для закрытия смены.")

        locked = WorkShift.objects.select_for_update().get(pk=shift.pk)
        if locked.status != WorkShift.Status.OPEN:
            raise ValidationError("Смена уже закрыта.")

        if actual_cash < 0:
            raise ValidationError("Сумма в кассе не может быть отрицательной.")

        expected_revenue = ShiftService.expected_revenue_for_shift(locked)
        expected_cash = ShiftService.expected_cash_for_shift(locked)
        variance = (actual_cash - expected_cash).quantize(Decimal("0.01"))
        threshold = Decimal(
            str(getattr(settings, "SHIFT_CASH_VARIANCE_COMMENT_THRESHOLD", "1.00"))
        )

        comment_text = (comment or "").strip()
        if abs(variance) > threshold and len(comment_text) < 3:
            raise ValidationError(
                f"Касса не сошлась на {variance} ₽. Напишите в комментарии, почему."
            )

        unfinished_count = ShiftService.count_unfinished(locked)
        if unfinished_count > 0 and len(comment_text) < 3:
            raise ValidationError(
                f"Незавершённых заказов: {unfinished_count}. "
                "Закройте или отмените их либо укажите комментарий: "
                "они перейдут в следующую смену."
            )

        now = timezone.now()
        locked.status = WorkShift.Status.CLOSED
        locked.closed_at = now
        locked.closed_by = user
        locked.expected_revenue = expected_revenue
        locked.expected_cash = expected_cash
        locked.actual_cash = actual_cash.quantize(Decimal("0.01"))
        locked.variance = variance
        locked.close_comment = comment_text
        locked.save()
        transaction.on_commit(lambda: send_shift_report(locked.pk))
        return locked

    @staticmethod
    def attendance_usernames(shift: WorkShift) -> dict[str, list[str]]:
        managers: list[str] = []
        washers: list[str] = []
        for row in shift.attendance.filter(present=True).select_related("user"):
            name = row.user.username
            if row.role_at_shift == ShiftAttendance.RoleAtShift.MANAGER:
                managers.append(name)
            else:
                washers.append(name)
        return {"managers": managers, "washers": washers}

    @staticmethod
    def z_report_context(shift: WorkShift) -> dict:
        end = ShiftService.revenue_period_end(shift)
        payments_qs = Payment.for_revenue().filter(
            order__shift_id=shift.pk,
            paid_at__gte=shift.opened_at,
            paid_at__lte=end,
        )
        orders_qs = Order.objects.filter(shift_id=shift.pk)
        return {
            "shift": shift,
            "attendance": ShiftService.attendance_usernames(shift),
            "expected_revenue": shift.expected_revenue or ShiftService.expected_revenue_for_shift(shift),
            "expected_cash": shift.expected_cash
            if shift.expected_cash is not None
            else ShiftService.expected_cash_for_shift(shift),
            "actual_cash": shift.actual_cash,
            "variance": shift.variance,
            "payment_types": payment_type_breakdown(payments_qs),
            "orders_count": orders_qs.count(),
            "closed_orders_count": orders_qs.filter(status=Order.Status.CLOSED).count(),
            "ready_for_payment_count": orders_qs.filter(
                status=Order.Status.READY_FOR_PAYMENT
            ).count(),
            "cash_operations": list(shift.cash_operations.filter(is_voided=False).order_by("occurred_at")),
        }
