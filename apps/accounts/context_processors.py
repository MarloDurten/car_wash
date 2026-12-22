from django.conf import settings

from apps.accounts.rbac import ROLE_LABELS, can_manage_orders, is_owner, role_name


def interface(request):
    """Название программы и права пользователя для меню."""
    ctx = {"brand": settings.SITE_NAME, "app_version": settings.APP_VERSION}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        ctx["ui_can_manage"] = can_manage_orders(user)
        ctx["ui_is_owner"] = is_owner(user)
        ctx["ui_role"] = ROLE_LABELS.get(role_name(user) or "", "")
    return ctx
