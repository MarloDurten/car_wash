from __future__ import annotations

from typing import TYPE_CHECKING

from apps.accounts.rbac import ROLE_WASHER, can_manage_orders, is_washer, role_name

if TYPE_CHECKING:
    from apps.accounts.models import User

    from .models import WorkShift


def can_open_close_shift(user: User) -> bool:
    return can_manage_orders(user)


def is_user_on_open_shift(user: User, shift: WorkShift | None = None) -> bool:
    from .services import ShiftService

    if shift is None:
        shift = ShiftService.get_open_shift()
    if shift is None:
        return False
    return shift.attendance.filter(user_id=user.pk, present=True).exists()
