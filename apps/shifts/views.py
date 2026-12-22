from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import FormView, ListView

from apps.accounts.csv_export import CsvExport
from apps.accounts.rbac import can_manage_orders, is_owner

from .forms import AddAttendanceForm, CashOperationForm, CloseShiftForm, OpenShiftForm
from .models import WorkShift
from .rbac import can_open_close_shift
from .services import ShiftService


class ShiftManageRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = reverse_lazy("login")

    def test_func(self):
        return can_open_close_shift(self.request.user)


class OpenShiftView(ShiftManageRequiredMixin, FormView):
    template_name = "shifts/open.html"
    form_class = OpenShiftForm

    def dispatch(self, request, *args, **kwargs):
        shift = ShiftService.get_open_shift()
        if shift is not None:
            # «Смена» в меню при открытой смене ведёт в её карточку: там касса и состав.
            return redirect("shifts:detail", pk=shift.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        return reverse("dashboard")

    def form_valid(self, form):
        if not form.cleaned_data.get("manager_present"):
            form.add_error("manager_present", "Отметьте, что вы сегодня работаете.")
            return self.form_invalid(form)

        washers = form.cleaned_data.get("washers") or []
        try:
            shift = ShiftService.open_shift(
                user=self.request.user,
                washer_ids=[w.pk for w in washers],
                manager_present=True,
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)

        messages.success(
            self.request,
            f"Смена №{shift.pk} открыта. Мойщиков: {len(washers)}.",
        )
        if shift.carried_over_count:
            messages.info(
                self.request,
                f"Из прошлых смен перенесено незавершённых заказов: {shift.carried_over_count}.",
            )
        return super().form_valid(form)


class CloseShiftView(ShiftManageRequiredMixin, FormView):
    template_name = "shifts/close.html"
    form_class = CloseShiftForm

    def dispatch(self, request, *args, **kwargs):
        self.shift = ShiftService.get_open_shift()
        if self.shift is None:
            messages.warning(request, "Нет открытой смены для закрытия.")
            return redirect("dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        return reverse("shifts:detail", kwargs={"pk": self.shift.pk})

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        expected = ShiftService.expected_revenue_for_shift(self.shift)
        expected_cash = ShiftService.expected_cash_for_shift(self.shift)
        ctx["shift"] = self.shift
        ctx["expected_revenue"] = expected
        ctx["expected_cash"] = expected_cash
        ctx["ready_for_payment_count"] = ShiftService.count_ready_for_payment(self.shift)
        ctx["unfinished_count"] = ShiftService.count_unfinished(self.shift)
        ctx["attendance"] = ShiftService.attendance_usernames(self.shift)
        return ctx

    def get_initial(self):
        expected_cash = ShiftService.expected_cash_for_shift(self.shift)
        return {"actual_cash": expected_cash}

    def form_valid(self, form):
        try:
            ShiftService.close_shift(
                shift=self.shift,
                user=self.request.user,
                actual_cash=form.cleaned_data["actual_cash"],
                comment=form.cleaned_data.get("comment") or "",
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)

        messages.success(self.request, f"Смена №{self.shift.pk} закрыта.")
        return super().form_valid(form)


class ShiftDetailView(LoginRequiredMixin, UserPassesTestMixin, View):
    login_url = reverse_lazy("login")

    def test_func(self):
        return can_manage_orders(self.request.user) or is_owner(self.request.user)

    def get(self, request, pk):
        shift = get_object_or_404(
            WorkShift.objects.select_related("opened_by", "closed_by"),
            pk=pk,
        )
        from django.db.models import Count

        from apps.orders.models import Order

        orders_qs = Order.objects.filter(shift_id=shift.pk)
        order_stats = orders_qs.values("status").annotate(c=Count("id"))

        can_edit = shift.status == WorkShift.Status.OPEN and can_manage_orders(request.user)
        return render(
            request,
            "shifts/detail.html",
            {
                "shift": shift,
                "attendance": ShiftService.attendance_usernames(shift),
                "order_stats": {r["status"]: r["c"] for r in order_stats},
                "orders_count": orders_qs.count(),
                "cash_operations": shift.cash_operations.filter(is_voided=False).order_by("occurred_at"),
                "cash_operation_form": CashOperationForm() if can_edit else None,
                "attendance_form": AddAttendanceForm(shift=shift) if can_edit else None,
            },
        )


class CashOperationCreateView(ShiftManageRequiredMixin, View):
    def post(self, request, pk):
        shift = get_object_or_404(WorkShift, pk=pk)
        form = CashOperationForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Проверьте сумму и комментарий.")
            return redirect("shifts:detail", pk=pk)
        try:
            ShiftService.record_cash_operation(shift=shift, user=request.user, **form.cleaned_data)
            messages.success(request, "Операция с кассой записана.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("shifts:detail", pk=pk)


class ShiftAttendanceAddView(ShiftManageRequiredMixin, View):
    def post(self, request, pk):
        shift = get_object_or_404(WorkShift, pk=pk)
        form = AddAttendanceForm(request.POST, shift=shift)
        if not form.is_valid():
            messages.error(request, "Выберите сотрудника, которого ещё нет в смене.")
            return redirect("shifts:detail", pk=pk)
        employee = form.cleaned_data["employee"]
        try:
            ShiftService.add_attendance(shift=shift, user=request.user, employee=employee)
            messages.success(request, f"{employee.username} добавлен(а) в смену.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("shifts:detail", pk=pk)


class ShiftListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    login_url = reverse_lazy("login")
    model = WorkShift
    template_name = "shifts/list.html"
    context_object_name = "shifts"
    paginate_by = 20

    def test_func(self):
        return is_owner(self.request.user) or self.request.user.is_superuser

    def get_queryset(self):
        return WorkShift.objects.select_related("opened_by", "closed_by").order_by(
            "-opened_at"
        )


class ShiftZReportView(LoginRequiredMixin, UserPassesTestMixin, View):
    login_url = reverse_lazy("login")

    def test_func(self):
        return can_manage_orders(self.request.user) or is_owner(self.request.user)

    def get(self, request, pk):
        shift = get_object_or_404(WorkShift.objects.select_related("opened_by", "closed_by"), pk=pk)
        return render(request, "shifts/z_report.html", ShiftService.z_report_context(shift))


class ShiftZReportCsvView(LoginRequiredMixin, UserPassesTestMixin, View):
    login_url = reverse_lazy("login")

    def test_func(self):
        return can_manage_orders(self.request.user) or is_owner(self.request.user)

    def get(self, request, pk):
        shift = get_object_or_404(WorkShift, pk=pk)
        ctx = ShiftService.z_report_context(shift)
        writer = CsvExport(f"itogi_smeny_{shift.pk}.csv")
        writer.writerow(["Итоги смены №", shift.pk])
        writer.writerow(["Открыта", timezone.localtime(shift.opened_at).strftime("%d.%m.%Y %H:%M")])
        writer.writerow(["Закрыта", timezone.localtime(shift.closed_at).strftime("%d.%m.%Y %H:%M") if shift.closed_at else ""])
        writer.writerow(["Выручка", ctx["expected_revenue"]])
        writer.writerow(["Должно быть в кассе", ctx["expected_cash"]])
        writer.writerow(["Посчитали в кассе", ctx["actual_cash"]])
        writer.writerow(["Расхождение", ctx["variance"]])
        writer.writerow([])
        writer.writerow(["Способ оплаты", "Сумма", "Оплат"])
        for row in ctx["payment_types"]:
            writer.writerow([row["label"], row["revenue"], row["payments_count"]])
        return writer.response
