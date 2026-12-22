from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.rbac import ROLE_MANAGER, ROLE_WASHER, can_manage_orders, is_owner
from apps.orders.models import Order, OrderWasher
from apps.orders.pricing import (
    order_manager_earnings_for_user,
    order_washer_earnings_for_user,
)
from apps.payments.models import Payment

from .models import EmployeePayout, EmployeePayoutAccrualLine


@dataclass
class AccrualLine:
    user_id: int
    username: str
    order_id: int
    share_kind: str
    amount: Decimal


class AccrualService:
    @staticmethod
    def closed_order_ids_in_period(dt_from, dt_to) -> list[int]:
        return list(
            Payment.for_revenue()
            .filter(paid_at__gte=dt_from, paid_at__lte=dt_to)
            .exclude(order_id__isnull=True)
            .values_list("order_id", flat=True)
            .distinct()
        )

    @staticmethod
    def build_accrual_lines(dt_from, dt_to) -> list[AccrualLine]:
        order_ids = AccrualService.closed_order_ids_in_period(dt_from, dt_to)
        orders = (
            Order.objects.filter(pk__in=order_ids, status=Order.Status.CLOSED)
            .select_related("manager")
            .prefetch_related("washers")
        )
        lines: list[AccrualLine] = []
        for order in orders:
            if order.manager_id:
                amt = order_manager_earnings_for_user(order, order.manager)
                if amt > 0:
                    lines.append(
                        AccrualLine(
                            user_id=order.manager_id,
                            username=order.manager.username,
                            order_id=order.pk,
                            share_kind=EmployeePayoutAccrualLine.ShareKind.MANAGER,
                            amount=amt,
                        )
                    )
            for washer in order.washers.all():
                amt = order_washer_earnings_for_user(order, washer)
                if amt > 0:
                    lines.append(
                        AccrualLine(
                            user_id=washer.pk,
                            username=washer.username,
                            order_id=order.pk,
                            share_kind=EmployeePayoutAccrualLine.ShareKind.WASHER,
                            amount=amt,
                        )
                    )
        return lines

    @staticmethod
    def accrual_totals_by_user(lines: list[AccrualLine]) -> dict[int, dict]:
        by_user: dict[int, dict] = {}
        for line in lines:
            bucket = by_user.setdefault(
                line.user_id,
                {"username": line.username, "total": Decimal("0")},
            )
            bucket["total"] += line.amount
        for bucket in by_user.values():
            bucket["total"] = bucket["total"].quantize(Decimal("0.01"))
        return by_user

    @staticmethod
    def unpaid_accrual_lines_for_employee(employee, dt_from, dt_to) -> list[AccrualLine]:
        """Строка начисления может войти только в одну неаннулированную ведомость."""
        candidates = [
            line
            for line in AccrualService.build_accrual_lines(dt_from, dt_to)
            if line.user_id == employee.pk
        ]
        if not candidates:
            return []

        already_allocated = set(
            EmployeePayoutAccrualLine.objects.filter(
                payout__employee_id=employee.pk,
                payout__is_voided=False,
                order_id__in=[line.order_id for line in candidates],
            ).values_list("order_id", "share_kind")
        )
        return [
            line
            for line in candidates
            if (line.order_id, line.share_kind) not in already_allocated
        ]

    @staticmethod
    def paid_totals_by_user(dt_from, dt_to) -> dict[int, Decimal]:
        rows = (
            EmployeePayout.objects.for_analytics()
            .filter(paid_at__gte=dt_from, paid_at__lte=dt_to)
            .values("employee_id")
            .annotate(total=Sum("amount"))
        )
        return {
            row["employee_id"]: Decimal(str(row["total"] or 0)).quantize(Decimal("0.01"))
            for row in rows
        }

    @staticmethod
    def reconciliation_rows(dt_from, dt_to) -> list[dict]:
        lines = AccrualService.build_accrual_lines(dt_from, dt_to)
        accrued = AccrualService.accrual_totals_by_user(lines)
        paid = AccrualService.paid_totals_by_user(dt_from, dt_to)
        user_ids = set(accrued.keys()) | set(paid.keys())
        # Имена берём из справочника: аванс мог получить тот, у кого ещё нет начислений.
        names = dict(
            get_user_model().objects.filter(pk__in=user_ids).values_list("pk", "username")
        )
        rows: list[dict] = []
        for uid in sorted(user_ids, key=lambda x: names.get(x, "")):
            acc = accrued.get(uid, {"total": Decimal("0")})
            paid_amt = paid.get(uid, Decimal("0"))
            balance = (acc["total"] - paid_amt).quantize(Decimal("0.01"))
            rows.append(
                {
                    "user_id": uid,
                    "username": names.get(uid, "—"),
                    "accrued": acc["total"],
                    "paid": paid_amt,
                    "balance": balance,
                }
            )
        return rows

    @staticmethod
    @transaction.atomic
    def create_payout(
        *,
        user,
        employee,
        payout_type: str,
        amount: Decimal,
        paid_at,
        comment: str = "",
        accrual_period_start: date | None = None,
        accrual_period_end: date | None = None,
        build_accrual_lines_from_period: bool = False,
        dt_from=None,
        dt_to=None,
    ) -> EmployeePayout:
        if not can_manage_orders(user):
            raise ValidationError("У вас нет прав записывать выплаты.")
        if not is_owner(user):
            # Менеджер выдаёт только аванс по поручению владельца, и не себе.
            if payout_type != EmployeePayout.PayoutType.ADVANCE:
                raise ValidationError("Менеджер может записать только аванс. Зарплату выдаёт владелец.")
            if employee.pk == user.pk:
                raise ValidationError("Аванс себе записывает владелец.")
            build_accrual_lines_from_period = False

        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
        if amount <= 0:
            raise ValidationError("Сумма выплаты должна быть больше нуля.")

        payout = EmployeePayout.objects.create(
            employee=employee,
            payout_type=payout_type,
            amount=amount,
            paid_at=paid_at or timezone.now(),
            recorded_by=user,
            comment=(comment or "").strip(),
            accrual_period_start=accrual_period_start,
            accrual_period_end=accrual_period_end,
        )

        if payout_type == EmployeePayout.PayoutType.PAYROLL and build_accrual_lines_from_period:
            if dt_from is None or dt_to is None:
                raise ValidationError("Укажите период, за который выдаёте зарплату.")
            # Блокируем заказы до проверки уже распределённых строк: два
            # одновременных формирования ведомости не должны оплатить один заказ дважды.
            candidate_ids = [
                ln.order_id
                for ln in AccrualService.build_accrual_lines(dt_from, dt_to)
                if ln.user_id == employee.pk
            ]
            if candidate_ids:
                list(Order.objects.select_for_update().filter(pk__in=candidate_ids))
            lines = AccrualService.unpaid_accrual_lines_for_employee(employee, dt_from, dt_to)
            line_sum = sum((ln.amount for ln in lines), Decimal("0")).quantize(Decimal("0.01"))
            if not lines:
                raise ValidationError(
                    "За этот период платить не за что: заказов нет или они уже оплачены."
                )
            if abs(line_sum - amount) > Decimal("0.01"):
                raise ValidationError(
                    f"За период заработано {line_sum} ₽, а вы указали {amount} ₽."
                )
            for ln in lines:
                EmployeePayoutAccrualLine.objects.create(
                    payout=payout,
                    order_id=ln.order_id,
                    share_kind=ln.share_kind,
                    amount=ln.amount,
                )

        return payout
