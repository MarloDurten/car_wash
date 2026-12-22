from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.rbac import can_manage_orders, is_owner
from apps.audit.models import AuditLog
from apps.orders.models import Order, OrderService
from apps.orders.pricing import (
    line_unit_price,
    order_discount_breakdown,
    order_gross_subtotal_for_compensation,
    order_manager_compensation_pool_from_gross,
    order_washer_compensation_pool_from_gross,
)
from apps.payroll.models import EmployeePayoutAccrualLine
from apps.shifts.gate import ensure_shift_gate
from apps.shifts.services import ShiftService

from .models import Payment

if TYPE_CHECKING:
    from apps.accounts.models import User


def _clear_order_services_prefetch(order: Order) -> None:
    """Сбросить кэш prefetch строк заказа после блокировки строк в БД."""
    cache = getattr(order, "_prefetched_objects_cache", None)
    if not isinstance(cache, dict):
        return
    if "order_services" in cache:
        del cache["order_services"]


class PaymentWorkflowService:
    @staticmethod
    def _ensure_order_belongs_to_open_shift(
        order: Order,
    ) -> None:
        if order.shift_id is None:
            raise ValidationError(
                "Заказ не привязан к открытой смене."
            )
        open_shift = ShiftService.get_open_shift()
        if open_shift is None:
            raise ValidationError("Смена ещё не открыта. Сначала откройте её.")
        if order.shift_id != open_shift.pk:
            raise ValidationError(
                "Это можно сделать только с заказом текущей смены."
            )

    @staticmethod
    def _freeze_order_service_line_subtotals(order: Order) -> None:
        """Фиксирует суммы строк для отчётов (цена×кол-во на момент закрытия)."""
        for item in order.order_services.all():
            price = line_unit_price(item)
            qty = Decimal(item.quantity or 0)
            sub = (price * qty).quantize(Decimal("0.01"))
            OrderService.objects.filter(order_id=order.pk, service_id=item.service_id).update(
                line_subtotal=sub,
                unit_price_at_close=price,
                service_name_at_close=(item.service.name or "")[:120],
            )

    @staticmethod
    @transaction.atomic
    def confirm_payment_and_close(
        *,
        order: Order,
        user: User,
        amount: Decimal,
        payment_type: str,
        payment_method: str,
    ) -> Payment:
        if not can_manage_orders(user):
            raise PermissionDenied("У вас нет прав принимать оплату.")
        ensure_shift_gate(user)
        if amount <= 0:
            raise ValidationError("Сумма оплаты должна быть больше нуля.")

        order_locked = Order.objects.select_for_update().get(pk=order.pk)
        list(
            OrderService.objects.filter(order_id=order_locked.pk)
            .select_related("service")
            .select_for_update()
        )
        _clear_order_services_prefetch(order_locked)

        if order_locked.status == Order.Status.CLOSED:
            raise ValidationError("Заказ уже закрыт.")
        if order_locked.status != Order.Status.READY_FOR_PAYMENT:
            raise ValidationError("Оплату можно принять, когда заказ готов к оплате.")
        PaymentWorkflowService._ensure_order_belongs_to_open_shift(order_locked)

        gross_subtotal, discount_amount, expected = order_discount_breakdown(order_locked)
        expected = expected.quantize(Decimal("0.01"))
        if amount.quantize(Decimal("0.01")) != expected:
            raise ValidationError(
                f"Сумма оплаты должна совпадать с суммой заказа ({expected} ₽). "
                "Измените состав услуг или скидку, затем подтвердите оплату."
            )

        PaymentWorkflowService._freeze_order_service_line_subtotals(order_locked)

        payment = Payment.objects.create(
            order=order_locked,
            amount=amount,
            payment_type=(payment_type or "").strip(),
            payment_method=(payment_method or "").strip(),
            is_advance=False,
        )
        order_locked.status = Order.Status.CLOSED
        order_locked.gross_subtotal_at_close = gross_subtotal
        order_locked.washer_pool_at_close = order_washer_compensation_pool_from_gross(order_locked)
        order_locked.manager_pool_at_close = order_manager_compensation_pool_from_gross(order_locked)
        order_locked.discount_amount_at_close = discount_amount
        order_locked.total_at_close = expected
        order_locked.save()
        return payment

    @staticmethod
    @transaction.atomic
    def reopen_closed_order(*, order: Order, user: User, reason: str) -> Order:
        reason_text = (reason or "").strip()
        if not reason_text:
            raise ValidationError("Напишите, почему исправляете оплату.")
        if not (user.is_superuser or is_owner(user)):
            raise PermissionDenied("Исправить оплату может только владелец.")
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status != Order.Status.CLOSED:
            raise ValidationError("Исправить оплату можно только у закрытого заказа.")
        PaymentWorkflowService._ensure_order_belongs_to_open_shift(locked)
        if EmployeePayoutAccrualLine.objects.filter(
            order_id=locked.pk,
            payout__is_voided=False,
        ).exists():
            raise ValidationError(
                "Нельзя исправить оплату: по этому заказу уже выплачена зарплата."
            )

        Payment.objects.filter(order_id=locked.pk, is_advance=False).update(is_voided=True)

        locked.status = Order.Status.READY_FOR_PAYMENT
        locked.gross_subtotal_at_close = None
        locked.washer_pool_at_close = None
        locked.manager_pool_at_close = None
        locked.discount_amount_at_close = None
        locked.total_at_close = None
        locked.save()
        AuditLog.objects.create(
            table_name="orders",
            record_id=locked.pk,
            action="UPDATE",
            old_values={"status": Order.Status.CLOSED},
            new_values={"status": Order.Status.READY_FOR_PAYMENT},
            changed_by=user,
            comment=f"Оплата исправлена: {reason_text}",
        )
        return locked

    @staticmethod
    @transaction.atomic
    def refund_closed_order(*, order: Order, user: User, reason: str) -> Payment:
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("Укажите причину возврата.")
        if not (user.is_superuser or is_owner(user)):
            raise PermissionDenied("Вернуть деньги может только владелец.")
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status != Order.Status.CLOSED:
            raise ValidationError("Возврат возможен только для закрытого заказа.")
        PaymentWorkflowService._ensure_order_belongs_to_open_shift(locked)
        if EmployeePayoutAccrualLine.objects.filter(order_id=locked.pk, payout__is_voided=False).exists():
            raise ValidationError("Нельзя вернуть деньги: по этому заказу уже выплачена зарплата.")
        original = Payment.for_revenue().filter(order_id=locked.pk, is_refund=False).select_for_update().first()
        if not original:
            raise ValidationError("Исходная оплата не найдена.")
        if Payment.objects.filter(reverses_payment_id=original.pk, is_voided=False).exists():
            raise ValidationError("Возврат по этой оплате уже оформлен.")
        refund = Payment.objects.create(
            order=locked, amount=-original.amount, payment_type=original.payment_type,
            payment_method=f"Возврат: {reason}"[:50], is_advance=False,
            is_refund=True, reverses_payment=original,
        )
        locked.status = Order.Status.REFUNDED
        locked.save(update_fields=["status", "updated_at"])
        AuditLog.objects.create(table_name="orders", record_id=locked.pk, action="UPDATE",
            old_values={"status": Order.Status.CLOSED}, new_values={"status": Order.Status.REFUNDED},
            changed_by=user, comment=f"Деньги возвращены: {reason}")
        return refund
