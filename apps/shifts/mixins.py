from django.contrib import messages
from django.shortcuts import redirect

from apps.accounts.rbac import can_manage_orders

from .gate import shift_gate_mode
from .services import ShiftService


class OpenShiftRequiredMixin:
    """
    Для manager/owner: редирект на открытие смены, если смены нет (режим warn).
    В strict блокировка в сервисах заказов/оплат.
    """

    def dispatch(self, request, *args, **kwargs):
        if (
            request.user.is_authenticated
            and can_manage_orders(request.user)
            and not request.user.is_superuser
            and shift_gate_mode() in ("warn", "strict")
            and ShiftService.get_open_shift() is None
        ):
            path = request.path
            if not path.startswith("/shifts/"):
                messages.warning(
                    request,
                    "Сначала откройте смену.",
                )
                return redirect("shifts:open")
        return super().dispatch(request, *args, **kwargs)
