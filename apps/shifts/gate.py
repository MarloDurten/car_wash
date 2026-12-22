from __future__ import annotations

import logging

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError

from apps.accounts.rbac import can_manage_orders, is_washer

from .rbac import is_user_on_open_shift
from .services import ShiftService

logger = logging.getLogger(__name__)


def shift_gate_mode() -> str:
    return getattr(settings, "SHIFT_GATE_MODE", "warn").lower()


def ensure_shift_gate(user) -> None:
    """Проверка открытой смены перед операциями с заказами/оплатой."""
    mode = shift_gate_mode()
    if mode == "off":
        return

    shift = ShiftService.get_open_shift()
    if shift is None:
        if mode == "strict":
            raise ValidationError(
                "Смена ещё не открыта. Сначала откройте её."
            )
        logger.warning("shift_gate: операция без открытой смены (режим warn), user=%s", user.pk)
        return

    if mode != "strict":
        return

    if is_washer(user):
        if not is_user_on_open_shift(user, shift):
            raise PermissionDenied(
                "Вы не внесены в состав открытой смены. Обратитесь к менеджеру."
            )
        return

    if can_manage_orders(user) and not is_user_on_open_shift(user, shift):
        raise ValidationError(
            "Вы не в составе открытой смены. Добавьте себя: меню «Смена» → «Добавить в смену»."
        )
