from apps.accounts.rbac import can_manage_orders, has_crm_access

from .services import ShiftService


def open_shift(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    shift = ShiftService.get_open_shift()
    ctx = {
        "open_work_shift": shift,
        "shift_attendance_summary": None,
    }
    if shift is not None:
        ctx["shift_attendance_summary"] = ShiftService.attendance_usernames(shift)
    ctx["show_shift_nav"] = has_crm_access(request.user) and (
        can_manage_orders(request.user) or shift is not None
    )
    return ctx
