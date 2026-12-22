from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Prefetch, QuerySet

if TYPE_CHECKING:
    from apps.accounts.models import User

ROLE_OWNER = "owner"
ROLE_MANAGER = "manager"
ROLE_WASHER = "washer"

# Как роль называется на экране; в базе остаются английские коды.
ROLE_LABELS = {
    ROLE_OWNER: "Владелец",
    ROLE_MANAGER: "Менеджер",
    ROLE_WASHER: "Мойщик",
}


def role_name(user: User) -> str | None:
    role = getattr(user, "role", None)
    return role.name if role else None


def is_owner(user: User) -> bool:
    return bool(user.is_superuser or role_name(user) == ROLE_OWNER)


def is_manager(user: User) -> bool:
    return role_name(user) == ROLE_MANAGER


def is_washer(user: User) -> bool:
    return role_name(user) == ROLE_WASHER


def has_crm_access(user: User) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return role_name(user) in (ROLE_OWNER, ROLE_MANAGER, ROLE_WASHER)


def can_manage_orders(user: User) -> bool:
    """Создание/редактирование заказа, назначение мойщиков."""
    if user.is_superuser:
        return True
    return role_name(user) in (ROLE_OWNER, ROLE_MANAGER)


def orders_queryset_for_user(user: User) -> QuerySet:
    from apps.orders.models import Order, OrderService

    qs = (
        Order.objects.select_related("client", "car", "box", "manager", "discount")
        .prefetch_related(
            Prefetch(
                "order_services",
                queryset=OrderService.objects.select_related("service"),
            ),
            "washers",
        )
        .order_by("-created_at", "-id")
    )
    if not user.is_authenticated:
        return qs.none()
    if user.is_superuser:
        return qs
    r = role_name(user)
    if r in (ROLE_OWNER, ROLE_MANAGER):
        return qs
    if r == ROLE_WASHER:
        return qs.filter(washers=user)
    return qs.none()
