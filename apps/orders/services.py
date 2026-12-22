from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from apps.accounts.rbac import ROLE_MANAGER, ROLE_OWNER, ROLE_WASHER, can_manage_orders, role_name
from apps.shifts.gate import ensure_shift_gate
from apps.shifts.services import ShiftService
from apps.audit.models import AuditLog
from apps.catalog.models import Service
from apps.clients.models import Car, Client
from apps.payments.models import Payment

from .models import Order, OrderService, OrderWasher
from .validators import ensure_unique_placeholder_plate, normalize_plate_ru

if TYPE_CHECKING:
    from apps.accounts.models import User


ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    Order.Status.PENDING: {Order.Status.IN_PROGRESS},
    Order.Status.IN_PROGRESS: {Order.Status.READY_FOR_PAYMENT},
    Order.Status.READY_FOR_PAYMENT: set(),
    Order.Status.CLOSED: set(),
}
DISCOUNT_REASON_TYPES = {
    "requires_reason",
    "owner_approval",
    "manual_reason",
    "требует_причину",
}
DISCOUNT_REASON_PREFIX = "Причина скидки:"


def _order_has_revenue_payment(order_id: int | None) -> bool:
    """Платежи, учитываемые в выручке (не аванс, не аннулирован)."""
    if not order_id:
        return False
    return Payment.for_revenue().filter(order_id=order_id).exists()


def _washer_assigned(order: Order, user: User) -> bool:
    return order.washers.filter(pk=user.pk).exists()


def can_transition_status(user: User, order: Order, new_status: str) -> bool:
    if order.status == Order.Status.CLOSED:
        return False
    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        return False
    if user.is_superuser:
        return True
    r = role_name(user)
    if r in (ROLE_OWNER, ROLE_MANAGER):
        return True
    if r == ROLE_WASHER:
        if _order_has_revenue_payment(order.pk):
            return False
        return _washer_assigned(order, user)
    return False


def next_status_choices_for(user: User, order: Order) -> list[tuple[str, str]]:
    """Допустимые целевые статусы с учётом роли (для UI)."""
    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    out: list[tuple[str, str]] = []
    for value, label in Order.Status.choices:
        if value in allowed and can_transition_status(user, order, value):
            out.append((value, label))
    return out


def _discount_requires_manager_reason(discount) -> bool:
    if not discount:
        return False
    discount_type = (getattr(discount, "type_of_discount", "") or "").lower()
    return any(token in discount_type for token in DISCOUNT_REASON_TYPES)


def discount_requires_manager_reason(discount) -> bool:
    return _discount_requires_manager_reason(discount)


def _extract_discount_reason(comment: str) -> str:
    text = (comment or "").strip()
    if not text:
        return ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.lower().startswith(DISCOUNT_REASON_PREFIX.lower()):
            return line[len(DISCOUNT_REASON_PREFIX) :].strip()
    return ""


def _validate_discount_policy(user: User, discount, comment: str = "") -> None:
    if not discount or discount.percentage is None:
        return
    if user.is_superuser:
        return
    r = role_name(user)
    if r == ROLE_MANAGER and _discount_requires_manager_reason(discount):
        reason = _extract_discount_reason(comment)
        if len(reason) < 5:
            raise ValidationError(
                "Для этой скидки менеджер обязан указать причину в комментарии "
                f"(строка '{DISCOUNT_REASON_PREFIX} ...')."
            )


def _audit_discount_reason_if_needed(*, user: User, order: Order, discount, comment: str) -> None:
    if user.is_superuser or role_name(user) != ROLE_MANAGER:
        return
    if not _discount_requires_manager_reason(discount):
        return
    reason = _extract_discount_reason(comment)
    if not reason:
        return
    AuditLog.objects.create(
        table_name="orders",
        record_id=order.pk,
        action="UPDATE",
        old_values={"discount_id": None},
        new_values={"discount_id": getattr(discount, "pk", None), "discount_reason_required": True},
        changed_by=user,
        comment=f"DISCOUNT_REASON: {reason}",
    )


class OrderWorkflowService:
    @staticmethod
    @transaction.atomic
    def cancel_order(*, order: Order, user: User, reason: str) -> Order:
        if not can_manage_orders(user):
            raise PermissionDenied("У вас нет прав отменять заказ.")
        reason = (reason or "").strip()
        if len(reason) < 3:
            raise ValidationError("Укажите причину отмены заказа.")
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status in (Order.Status.CLOSED, Order.Status.REFUNDED, Order.Status.CANCELLED):
            raise ValidationError("Этот заказ нельзя отменить.")
        if _order_has_revenue_payment(locked.pk):
            raise ValidationError("Заказ с оплатой отменять нельзя: оформите возврат.")
        old_status = locked.status
        locked.status = Order.Status.CANCELLED
        locked.comment = f"{locked.comment}\nОтмена: {reason}".strip()
        locked.save()
        AuditLog.objects.create(table_name="orders", record_id=locked.pk, action="UPDATE",
            old_values={"status": old_status}, new_values={"status": Order.Status.CANCELLED},
            changed_by=user, comment=f"Отмена заказа: {reason}")
        return locked
    @staticmethod
    def _normalize_plate(plate: str) -> str:
        if not (plate or "").strip():
            return ""
        try:
            return normalize_plate_ru(plate)
        except ValidationError:
            return (plate or "").strip().upper()

    @staticmethod
    def _create_order_core(
        *,
        user: User,
        client: Client,
        car: Car,
        box,
        discount,
        comment: str,
        service_ids: list[int],
        washer_ids: list[int],
        car_model_override: str = "",
        car_category_override: str = "",
        custom_prices: dict | None = None,
        car_class: int | None = None,
    ) -> Order:
        if not can_manage_orders(user):
            raise PermissionDenied("У вас нет прав создавать заказ.")
        ensure_shift_gate(user)
        if not service_ids:
            raise ValidationError("Выберите хотя бы одну услугу.")
        if car.owner_id != client.id:
            raise ValidationError("Автомобиль не принадлежит выбранному клиенту.")
        if car_model_override or car_category_override:
            next_model = (car_model_override or "").strip()
            next_category = (car_category_override or "").strip()
            changed = False
            if next_model and next_model != (car.model or ""):
                car.model = next_model
                changed = True
            if next_category and next_category != (car.category or ""):
                car.category = next_category
                changed = True
            if changed:
                car.save(update_fields=["model", "category"])
        _validate_discount_policy(user, discount, comment)

        manager = user if role_name(user) in (ROLE_OWNER, ROLE_MANAGER) or user.is_superuser else None
        open_shift = ShiftService.get_open_shift()
        order = Order.objects.create(
            client=client,
            car=car,
            box=box,
            manager=manager,
            discount=discount,
            status=Order.Status.PENDING,
            comment=comment or "",
            shift=open_shift,
        )
        OrderWorkflowService._sync_services(order, service_ids, custom_prices)
        OrderWorkflowService._sync_washers(order, washer_ids, user)
        OrderWorkflowService._remember_car_class(car, car_class)
        _audit_discount_reason_if_needed(
            user=user,
            order=order,
            discount=discount,
            comment=comment or "",
        )
        return order

    @staticmethod
    @transaction.atomic
    def create_order(
        *,
        user: User,
        client,
        car,
        box,
        discount,
        comment: str,
        service_ids: list[int],
        washer_ids: list[int],
        car_model_override: str = "",
        car_category_override: str = "",
        custom_prices: dict | None = None,
        car_class: int | None = None,
    ) -> Order:
        if car.owner_id != client.id:
            raise ValidationError("Автомобиль не принадлежит выбранному клиенту.")
        return OrderWorkflowService._create_order_core(
            user=user,
            client=client,
            car=car,
            box=box,
            discount=discount,
            comment=comment,
            service_ids=service_ids,
            washer_ids=washer_ids,
            car_model_override=car_model_override,
            car_category_override=car_category_override,
            custom_prices=custom_prices,
            car_class=car_class,
        )

    @staticmethod
    @transaction.atomic
    def create_order_new_client(
        *,
        user: User,
        full_name: str,
        phone: str,
        license_plate: str | None,
        car_model: str,
        car_category: str,
        box,
        discount,
        comment: str,
        service_ids: list[int],
        washer_ids: list[int],
        custom_prices: dict | None = None,
        car_class: int | None = None,
    ) -> Order:
        name = (full_name or "").strip()
        if not name:
            raise ValidationError("Укажите имя или название клиента.")

        if license_plate:
            plate = OrderWorkflowService._normalize_plate(license_plate)
        else:
            plate = ensure_unique_placeholder_plate()

        client = Client.objects.create(
            full_name=name,
            phone=(phone or "").strip(),
            client_type="physical",
            permanent_discount=0,
        )
        try:
            car = Car.objects.create(
                owner=client,
                license_plate=plate,
                model=(car_model or "").strip(),
                category=(car_category or "").strip(),
            )
        except IntegrityError as exc:
            raise ValidationError(
                "Автомобиль с таким госномером уже есть в базе. Выберите клиента из списка или проверьте номер."
            ) from exc
        return OrderWorkflowService._create_order_core(
            user=user,
            client=client,
            car=car,
            box=box,
            discount=discount,
            comment=comment,
            service_ids=service_ids,
            washer_ids=washer_ids,
            custom_prices=custom_prices,
            car_class=car_class,
        )

    @staticmethod
    @transaction.atomic
    def update_order(
        *,
        order: Order,
        user: User,
        client,
        car,
        box,
        discount,
        comment: str,
        service_ids: list[int],
        washer_ids: list[int],
        custom_prices: dict | None = None,
        car_class: int | None = None,
    ) -> Order:
        if not can_manage_orders(user):
            raise PermissionDenied("У вас нет прав менять заказ.")
        ensure_shift_gate(user)
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status not in Order.UNFINISHED_STATUSES:
            raise ValidationError("Нельзя редактировать закрытый, отменённый или возвращённый заказ.")
        if not service_ids:
            raise ValidationError("Должна остаться хотя бы одна услуга.")
        if car.owner_id != client.id:
            raise ValidationError("Автомобиль не принадлежит выбранному клиенту.")
        _validate_discount_policy(user, discount, comment)

        locked.client = client
        locked.car = car
        locked.box = box
        locked.discount = discount
        locked.comment = comment or ""
        locked.save()
        OrderWorkflowService._sync_services(locked, service_ids, custom_prices)
        OrderWorkflowService._sync_washers(locked, washer_ids, user)
        OrderWorkflowService._remember_car_class(car, car_class)
        _audit_discount_reason_if_needed(
            user=user,
            order=locked,
            discount=discount,
            comment=comment or "",
        )
        return locked

    @staticmethod
    @transaction.atomic
    def transition_order_status(*, order: Order, user: User, new_status: str) -> Order:
        ensure_shift_gate(user)
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status == Order.Status.CLOSED:
            raise ValidationError("Заказ уже закрыт.")
        if not can_transition_status(user, locked, new_status):
            raise PermissionDenied("У вас нет прав менять статус этого заказа.")
        locked.refresh_from_db(fields=["status"])
        if locked.status == Order.Status.CLOSED:
            raise ValidationError("Заказ уже закрыт.")
        if not can_transition_status(user, locked, new_status):
            raise PermissionDenied("У вас нет прав менять статус этого заказа.")
        locked.status = new_status
        locked.save()
        return locked

    @staticmethod
    def _line_prices(service_ids: set[int], custom_prices: dict | None) -> dict[int, Decimal | None]:
        """Цена строки для каждой услуги: вписанная для услуг «от», для остальных None (из прайса)."""
        custom_prices = custom_prices or {}
        services = {s.pk: s for s in Service.objects.filter(pk__in=service_ids)}
        if len(services) != len(service_ids):
            raise ValidationError("Одной из выбранных услуг больше нет в прайсе. Обновите страницу.")
        classes = {s.car_class for s in services.values() if s.car_class}
        if len(classes) > 1:
            raise ValidationError("Отмечены услуги для разных классов машины. Оставьте услуги одного класса.")
        prices: dict[int, Decimal | None] = {}
        for sid, service in services.items():
            if not service.price_is_minimum:
                prices[sid] = None
                continue
            value = custom_prices.get(sid)
            if value is None:
                raise ValidationError(f"Впишите цену для «{service.name}»: от {service.price} ₽.")
            value = Decimal(value).quantize(Decimal("0.01"))
            if value < service.price:
                raise ValidationError(f"Цена для «{service.name}» не может быть меньше {service.price} ₽.")
            prices[sid] = value
        return prices

    @staticmethod
    def _sync_services(order: Order, service_ids: list[int], custom_prices: dict | None = None) -> None:
        target = set(service_ids)
        prices = OrderWorkflowService._line_prices(target, custom_prices)
        lines = {line.service_id: line for line in order.order_services.all()}
        to_remove = set(lines) - target
        if to_remove:
            OrderService.objects.filter(order=order, service_id__in=to_remove).delete()
        for sid in target:
            if sid not in lines:
                OrderService.objects.create(order=order, service_id=sid, quantity=1, unit_price=prices[sid])
            elif lines[sid].unit_price != prices[sid]:
                OrderService.objects.filter(order=order, service_id=sid).update(unit_price=prices[sid])
        cache = getattr(order, "_prefetched_objects_cache", None)
        if cache and "order_services" in cache:
            del cache["order_services"]

    @staticmethod
    def _remember_car_class(car, car_class: int | None) -> None:
        """Класс запоминается у машины: в следующий раз он выберется сам."""
        if not car or not car_class:
            return
        label = f"{car_class} класс"
        if (car.category or "") != label:
            car.category = label
            car.save(update_fields=["category"])

    @staticmethod
    def _sync_washers(order: Order, washer_ids: list[int], acting_user: User) -> None:
        target = set(washer_ids)
        existing = set(order.order_washers.values_list("washer_id", flat=True))
        to_remove = existing - target
        if to_remove:
            OrderWasher.objects.filter(order=order, washer_id__in=to_remove).delete()
        to_add = target - existing
        for wid in to_add:
            OrderWasher.objects.create(order=order, washer_id=wid)
