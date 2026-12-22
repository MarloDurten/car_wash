from __future__ import annotations

from datetime import datetime, time

from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import Q, QuerySet
from django.utils import timezone
from django.views.generic import ListView

from apps.accounts.rbac import has_crm_access, is_owner
from apps.catalog.models import Box, Discount, Service

from .labels import ACTIONS, change_lines, table_label
from .models import AuditLog

IMPORTANT_FIELDS = {
    "status",
    "manager_id",
    "discount_id",
    "comment",
}
DISCOUNT_REASON_AUDIT_PREFIX = "DISCOUNT_REASON:"


def changed_fields_summary(entry: AuditLog) -> list[str]:
    old_data = entry.old_values or {}
    new_data = entry.new_values or {}
    fields = sorted(k for k in set(old_data.keys()) | set(new_data.keys()) if k in IMPORTANT_FIELDS)
    labels = {
        "status": "Статус",
        "manager_id": "Менеджер",
        "discount_id": "Скидка",
        "comment": "Комментарий",
    }
    return [labels.get(name, name) for name in fields]


def is_discount_reason_entry(entry: AuditLog) -> bool:
    comment = (entry.comment or "").strip()
    return comment.startswith(DISCOUNT_REASON_AUDIT_PREFIX)


def _names() -> dict:
    """Имена для журнала: в записях лежат только номера."""
    users = dict(get_user_model().objects.values_list("pk", "username"))
    return {
        "service_id": dict(Service.objects.values_list("pk", "name")),
        "box_id": dict(Box.objects.values_list("pk", "name")),
        "discount_id": {d.pk: str(d) for d in Discount.objects.all()},
        **dict.fromkeys(("washer_id", "employee_id", "user_id", "manager_id"), users),
    }


class AuditAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        names = _names()
        for entry in ctx["entries"]:
            entry.ui_lines = change_lines(entry, names)
        return ctx

    def test_func(self) -> bool:
        user = self.request.user
        return has_crm_access(user) and (user.is_superuser or is_owner(user))


class AuditOrderHistoryView(AuditAccessMixin, ListView):
    model = AuditLog
    template_name = "audit/order_audit.html"
    context_object_name = "entries"
    paginate_by = 25

    def get_queryset(self) -> QuerySet:
        order_id = self.kwargs["order_id"]
        return (
            AuditLog.objects.select_related("changed_by")
            .filter(
                Q(table_name="orders", record_id=order_id)
                | Q(table_name="order_services", record_id=order_id)
                | Q(table_name="order_washers", record_id=order_id)
                # record_id платежа — номер платежа, поэтому ищем по номеру заказа внутри записи.
                | Q(table_name="payments", new_values__order_id=order_id)
                | Q(table_name="payments", old_values__order_id=order_id)
            )
            .order_by("-changed_at", "-id")
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["order_id"] = self.kwargs["order_id"]
        return ctx


class AuditGlobalHistoryView(AuditAccessMixin, ListView):
    model = AuditLog
    template_name = "audit/history.html"
    context_object_name = "entries"
    paginate_by = 50

    def _parse_date(self, value: str | None):
        if not value:
            return None
        try:
            d = datetime.strptime(value, "%Y-%m-%d").date()
            return timezone.make_aware(datetime.combine(d, time.min))
        except ValueError:
            return None

    def _parse_date_to(self, value: str | None):
        if not value:
            return None
        try:
            d = datetime.strptime(value, "%Y-%m-%d").date()
            return timezone.make_aware(datetime.combine(d, time.max))
        except ValueError:
            return None

    def get_queryset(self) -> QuerySet:
        qs = AuditLog.objects.select_related("changed_by").all().order_by("-changed_at", "-id")

        table_name = (self.request.GET.get("table") or "").strip()
        action = (self.request.GET.get("action") or "").strip().upper()
        changed_by = (self.request.GET.get("changed_by") or "").strip()
        q = (self.request.GET.get("q") or "").strip()
        date_from = self._parse_date(self.request.GET.get("date_from"))
        date_to = self._parse_date_to(self.request.GET.get("date_to"))

        if table_name:
            qs = qs.filter(table_name=table_name)
        if action in {"INSERT", "UPDATE", "DELETE"}:
            qs = qs.filter(action=action)
        if changed_by.isdigit():
            qs = qs.filter(changed_by_id=int(changed_by))
        if date_from:
            qs = qs.filter(changed_at__gte=date_from)
        if date_to:
            qs = qs.filter(changed_at__lte=date_to)
        if q:
            qs = qs.filter(Q(comment__icontains=q) | Q(table_name__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        base_qs = AuditLog.objects.all()
        ctx["filters"] = {
            "table": self.request.GET.get("table", ""),
            "action": self.request.GET.get("action", ""),
            "changed_by": self.request.GET.get("changed_by", ""),
            "q": self.request.GET.get("q", ""),
            "date_from": self.request.GET.get("date_from", ""),
            "date_to": self.request.GET.get("date_to", ""),
        }
        names = set(base_qs.order_by().values_list("table_name", flat=True).distinct())
        ctx["table_options"] = sorted(((n, table_label(n)) for n in names), key=lambda x: x[1])
        ctx["action_options"] = list(ACTIONS.items())
        ctx["changed_by_options"] = (
            base_qs.order_by("changed_by__username")
            .exclude(changed_by_id__isnull=True)
            .values_list("changed_by_id", "changed_by__username")
            .distinct()
        )
        return ctx
