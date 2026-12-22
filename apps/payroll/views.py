from datetime import datetime, time
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import FormView, TemplateView

from apps.accounts.rbac import can_manage_orders, has_crm_access, is_owner
from apps.accounts.views import _parse_date

from .forms import EmployeePayoutForm
from .models import EmployeePayout
from .services import AccrualService


class PayrollManageMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = reverse_lazy("login")

    def test_func(self):
        return has_crm_access(self.request.user) and can_manage_orders(self.request.user)


class PayrollOwnerMixin(PayrollManageMixin):
    """Кто сколько заработал и получил — только владелец."""

    def test_func(self):
        return has_crm_access(self.request.user) and is_owner(self.request.user)


class PayoutCreateView(PayrollManageMixin, FormView):
    template_name = "payroll/payout_form.html"
    form_class = EmployeePayoutForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_success_url(self):
        if is_owner(self.request.user):
            return str(reverse_lazy("payroll:reconciliation"))
        return str(reverse_lazy("payroll:create"))

    def form_valid(self, form):
        cd = form.cleaned_data
        dt_from = dt_to = None
        if cd.get("accrual_period_start") and cd.get("accrual_period_end"):
            d1, d2 = cd["accrual_period_start"], cd["accrual_period_end"]
            if d1 > d2:
                d1, d2 = d2, d1
            dt_from = timezone.make_aware(datetime.combine(d1, time.min))
            dt_to = timezone.make_aware(datetime.combine(d2, time.max))

        try:
            payout = AccrualService.create_payout(
                user=self.request.user,
                employee=cd["employee"],
                payout_type=cd.get("payout_type") or EmployeePayout.PayoutType.ADVANCE,
                amount=cd["amount"],
                paid_at=cd.get("paid_at") or timezone.now(),
                comment=cd.get("comment") or "",
                accrual_period_start=cd.get("accrual_period_start"),
                accrual_period_end=cd.get("accrual_period_end"),
                build_accrual_lines_from_period=bool(cd.get("build_accrual_lines")),
                dt_from=dt_from,
                dt_to=dt_to,
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)

        what = "Выплата записана" if is_owner(self.request.user) else f"Аванс {payout.employee.username} на {payout.amount} ₽ записан"
        messages.success(self.request, f"{what}. Если платили наличными, запишите и в кассу: «Смена» → «Расход из кассы».")
        return super().form_valid(form)


class PayrollReconciliationView(PayrollOwnerMixin, TemplateView):
    template_name = "payroll/reconciliation.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = timezone.localdate()
        date_from = _parse_date(self.request.GET.get("date_from")) or today
        date_to = _parse_date(self.request.GET.get("date_to")) or today
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        dt_from = timezone.make_aware(datetime.combine(date_from, time.min))
        dt_to = timezone.make_aware(datetime.combine(date_to, time.max))
        ctx["date_from"] = date_from
        ctx["date_to"] = date_to
        ctx["rows"] = AccrualService.reconciliation_rows(dt_from, dt_to)
        return ctx


class PayoutListView(PayrollOwnerMixin, TemplateView):
    template_name = "payroll/payout_list.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["payouts"] = (
            EmployeePayout.objects.for_analytics()
            .select_related("employee", "recorded_by")
            .order_by("-paid_at")[:50]
        )
        return ctx
