from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.views import View

from apps.accounts.rbac import can_manage_orders, has_crm_access, is_owner, orders_queryset_for_user
from apps.shifts.mixins import OpenShiftRequiredMixin

from .forms import CloseOrderPaymentForm, RefundOrderForm, ReopenOrderForm
from .services import PaymentWorkflowService


class CloseOrderWithPaymentView(OpenShiftRequiredMixin, LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self) -> bool:
        user = self.request.user
        return has_crm_access(user) and can_manage_orders(user)

    def post(self, request, order_id: int):
        order = get_object_or_404(orders_queryset_for_user(request.user), pk=order_id)
        form = CloseOrderPaymentForm(request.POST, order=order)
        if not form.is_valid():
            messages.error(request, "Проверьте сумму и способ оплаты.")
            return redirect("orders:detail", pk=order.pk)

        try:
            payment = PaymentWorkflowService.confirm_payment_and_close(
                order=order,
                user=request.user,
                amount=form.cleaned_data["amount"],
                payment_type=form.cleaned_data["payment_type"],
                payment_method=form.cleaned_data["payment_method"],
            )
            messages.success(
                request,
                "Оплата принята, заказ закрыт.",
            )
        except ValidationError as e:
            for msg in e.messages:
                messages.error(request, msg)
        except PermissionDenied as e:
            messages.error(request, str(e) or "Недостаточно прав.")

        return redirect("orders:detail", pk=order.pk)


class ReopenClosedOrderView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self) -> bool:
        user = self.request.user
        return has_crm_access(user) and (user.is_superuser or is_owner(user))

    def post(self, request, order_id: int):
        order = get_object_or_404(orders_queryset_for_user(request.user), pk=order_id)
        form = ReopenOrderForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Напишите, почему исправляете оплату.")
            return redirect("orders:detail", pk=order.pk)
        try:
            PaymentWorkflowService.reopen_closed_order(
                order=order,
                user=request.user,
                reason=form.cleaned_data["reason"],
            )
            messages.success(request, "Оплата отменена. Примите её заново.")
        except ValidationError as e:
            for msg in e.messages:
                messages.error(request, msg)
        except PermissionDenied as e:
            messages.error(request, str(e) or "Недостаточно прав.")
        return redirect("orders:detail", pk=order.pk)


class RefundClosedOrderView(LoginRequiredMixin, UserPassesTestMixin, View):
    def test_func(self) -> bool:
        user = self.request.user
        return has_crm_access(user) and (user.is_superuser or is_owner(user))

    def post(self, request, order_id: int):
        order = get_object_or_404(orders_queryset_for_user(request.user), pk=order_id)
        form = RefundOrderForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Укажите причину возврата.")
            return redirect("orders:detail", pk=order.pk)
        try:
            PaymentWorkflowService.refund_closed_order(order=order, user=request.user, reason=form.cleaned_data["reason"])
            messages.success(request, "Возврат денег записан.")
        except ValidationError as e:
            for msg in e.messages:
                messages.error(request, msg)
        except PermissionDenied as e:
            messages.error(request, str(e) or "Недостаточно прав.")
        return redirect("orders:detail", pk=order.pk)
