from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Prefetch, QuerySet
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse_lazy
from django.views import View
from django.views.static import serve
from django.views.generic import DetailView, FormView, ListView, TemplateView

from apps.accounts.rbac import (
    can_manage_orders,
    has_crm_access,
    is_manager,
    is_owner,
    is_washer,
    orders_queryset_for_user,
)
from apps.shifts.mixins import OpenShiftRequiredMixin
from apps.accounts.views import _parse_date
from apps.audit.models import AuditLog
from apps.catalog.models import Discount
from apps.clients.models import Car
from apps.payments.forms import CloseOrderPaymentForm, ReopenOrderForm
from apps.payments.models import Payment

from .forms import (
    CancelOrderForm,
    DelayReasonForm,
    OrderCreateForm,
    OrderEditorForm,
    car_class_from_category,
)
from .models import Order
from .pricing import (
    order_manager_earnings_for_user,
    order_total_amount,
    order_washer_earnings_for_user,
)
from .photo_services import OrderPhotoService
from .services import (
    DISCOUNT_REASON_PREFIX,
    OrderWorkflowService,
    discount_requires_manager_reason,
    next_status_choices_for,
)


def _discount_ids_requiring_reason() -> list[int]:
    ids: list[int] = []
    for discount in Discount.objects.all():
        if discount_requires_manager_reason(discount):
            ids.append(discount.pk)
    return ids


def _service_pricing_context(form, saved_prices: dict | None = None) -> dict:
    """Классы машин, услуги «от» с полями цены и класс каждой машины — для формы заказа."""
    saved_prices = saved_prices or {}
    services = list(form.fields["services"].queryset)
    minimum = []
    for service in services:
        if not service.price_is_minimum:
            continue
        if form.is_bound:
            value = form.data.get(f"price_{service.pk}", "")
        else:
            saved = saved_prices.get(service.pk)
            value = f"{saved:.0f}" if saved is not None else ""
        minimum.append({"service": service, "value": value})
    car_classes = {}
    for pk, category in Car.objects.values_list("pk", "category"):
        cls = car_class_from_category(category)
        if cls:
            car_classes[pk] = cls
    return {
        "has_car_classes": any(s.car_class for s in services),
        "minimum_services": minimum,
        "car_classes": car_classes,
    }


def _washer_earnings_date_bounds(request):
    today = timezone.localdate()
    date_from = _parse_date(request.GET.get("date_from")) or today
    date_to = _parse_date(request.GET.get("date_to")) or today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    dt_from = timezone.make_aware(datetime.combine(date_from, time.min))
    dt_to = timezone.make_aware(datetime.combine(date_to, time.max))
    return date_from, date_to, dt_from, dt_to


@login_required
def protected_media(request, path: str):
    """Фото машин: отдаём сами (nginx на точке нет) и только сотрудникам CRM."""
    if not has_crm_access(request.user):
        raise PermissionDenied
    return serve(request, path, document_root=settings.MEDIA_ROOT)


class CrmRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = reverse_lazy("login")

    def test_func(self) -> bool:
        return has_crm_access(self.request.user)


class OrderListView(CrmRequiredMixin, ListView):
    model = Order
    template_name = "orders/order_list.html"
    context_object_name = "orders"
    paginate_by = 25

    def get_queryset(self) -> QuerySet:
        qs = orders_queryset_for_user(self.request.user)
        st = self.request.GET.get("status")
        if st in dict(Order.Status.choices):
            qs = qs.filter(status=st)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["status_filter"] = self.request.GET.get("status") or ""
        ctx["status_choices"] = Order.Status.choices
        ctx["can_manage_orders"] = can_manage_orders(self.request.user)
        ctx["is_washer"] = is_washer(self.request.user)
        now = timezone.now()
        user = self.request.user
        for o in ctx["orders"]:
            o.ui_total = order_total_amount(o)
            if ctx["is_washer"]:
                o.ui_washer_earn = order_washer_earnings_for_user(o, user)
            o.ui_next_actions = next_status_choices_for(self.request.user, o)
            o.ui_is_final = o.status not in Order.UNFINISHED_STATUSES
            if not o.ui_is_final and o.updated_at:
                age_minutes = int((now - o.updated_at).total_seconds() // 60)
                o.ui_age_minutes = age_minutes
                o.ui_is_stuck = age_minutes >= 45
            else:
                o.ui_age_minutes = 0
                o.ui_is_stuck = False
        return ctx


class OrderDetailView(CrmRequiredMixin, DetailView):
    model = Order
    template_name = "orders/order_detail.html"
    context_object_name = "order"

    def get_queryset(self) -> QuerySet:
        return orders_queryset_for_user(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["status_actions"] = next_status_choices_for(self.request.user, self.object)
        ctx["can_manage_orders"] = can_manage_orders(self.request.user)
        ctx["can_view_audit"] = is_owner(self.request.user)
        owner_sees_closed = bool(
            self.object.status == Order.Status.CLOSED
            and (self.request.user.is_superuser or is_owner(self.request.user))
        )
        # Исправить оплату и вернуть деньги можно только в смене этого заказа, пока она открыта.
        shift_open = bool(self.object.shift_id and self.object.shift.status == "open")
        ctx["can_reopen_order"] = owner_sees_closed and shift_open
        ctx["closed_shift_refund_note"] = owner_sees_closed and not shift_open
        ctx["can_cancel_order"] = bool(ctx["can_manage_orders"] and self.object.status in Order.UNFINISHED_STATUSES)
        ctx["can_edit_order"] = ctx["can_cancel_order"]
        ctx["order_total"] = order_total_amount(self.object)
        ctx["is_washer"] = is_washer(self.request.user)
        if ctx["is_washer"]:
            ctx["washer_earn"] = order_washer_earnings_for_user(self.object, self.request.user)
        else:
            ctx["washer_earn"] = None
        if ctx["can_manage_orders"] and self.object.status == Order.Status.READY_FOR_PAYMENT:
            ctx["close_payment_form"] = CloseOrderPaymentForm(
                initial={"amount": ctx["order_total"]},
                order=self.object,
            )
        if ctx["can_edit_order"]:
            ctx["delay_reason_form"] = DelayReasonForm()
        if ctx["can_reopen_order"]:
            ctx["reopen_order_form"] = ReopenOrderForm()
            from apps.payments.forms import RefundOrderForm
            ctx["refund_order_form"] = RefundOrderForm()
        if ctx["can_cancel_order"]:
            ctx["cancel_order_form"] = CancelOrderForm()
        ctx["order_photos"] = OrderPhotoService.photos_for_order(order_id=self.object.pk)
        return ctx

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        new_status = request.POST.get("status_to")
        if not new_status:
            messages.error(request, "Выберите, что сделать с заказом.")
            return redirect("orders:detail", pk=self.object.pk)
        try:
            OrderWorkflowService.transition_order_status(
                order=self.object,
                user=request.user,
                new_status=new_status,
            )
            messages.success(request, "Статус заказа обновлён.")
        except ValidationError as e:
            for msg in e.messages:
                messages.error(request, msg)
        except PermissionDenied as e:
            messages.error(request, str(e) or "Недостаточно прав.")
        return redirect("orders:detail", pk=self.object.pk)


class OrderCreateView(OpenShiftRequiredMixin, CrmRequiredMixin, FormView):
    form_class = OrderCreateForm
    template_name = "orders/order_form.html"

    def test_func(self) -> bool:
        return has_crm_access(self.request.user) and can_manage_orders(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["form_title"] = "Новый заказ"
        ctx["is_edit"] = False
        ctx["is_create"] = True
        ctx["discount_reason_prefix"] = DISCOUNT_REASON_PREFIX
        ctx["discount_ids_requiring_reason"] = _discount_ids_requiring_reason()
        ctx["car_owners"] = dict(Car.objects.values_list("pk", "owner_id"))
        ctx["anpr_enabled"] = bool(getattr(settings, "ANPR_ENABLED", False))
        ctx.update(_service_pricing_context(ctx["form"]))
        return ctx

    def form_valid(self, form):
        cd = form.cleaned_data
        try:
            if cd["client_mode"] == OrderCreateForm.CLIENT_NEW:
                order = OrderWorkflowService.create_order_new_client(
                    user=self.request.user,
                    full_name=cd["new_client_name"],
                    phone=cd.get("new_client_phone_resolved") or "",
                    license_plate=cd.get("new_car_plate_resolved"),
                    car_model=cd.get("new_car_model") or "",
                    car_category=cd.get("new_car_category") or "",
                    box=cd["box"],
                    discount=cd["discount"],
                    comment=cd["comment"],
                    service_ids=list(cd["services"].values_list("pk", flat=True)),
                    washer_ids=list(cd["washers"].values_list("pk", flat=True)),
                    custom_prices=cd.get("custom_prices"),
                    car_class=cd.get("car_class_resolved"),
                )
                messages.info(
                    self.request,
                    "Новый клиент и автомобиль сохранены в базе; исправить их может владелец в разделе «Настройки».",
                )
            else:
                order = OrderWorkflowService.create_order(
                    user=self.request.user,
                    client=cd["client"],
                    car=cd["car"],
                    box=cd["box"],
                    discount=cd["discount"],
                    comment=cd["comment"],
                    service_ids=list(cd["services"].values_list("pk", flat=True)),
                    washer_ids=list(cd["washers"].values_list("pk", flat=True)),
                    car_model_override=cd.get("car_model_override") or "",
                    car_category_override=cd.get("car_category_override") or "",
                    custom_prices=cd.get("custom_prices"),
                    car_class=cd.get("car_class_resolved"),
                )
            photo_token = (cd.get("photo_token") or "").strip()
            if photo_token:
                OrderPhotoService.attach_photo_to_order(
                    order=order,
                    photo_token=photo_token,
                    acting_user=self.request.user,
                    source=cd.get("capture_source") or "manual",
                )
        except ValidationError as e:
            for msg in e.messages:
                form.add_error(None, msg)
            return self.form_invalid(form)
        messages.success(self.request, f"Заказ №{order.pk} создан.")
        return redirect("orders:detail", pk=order.pk)


class OrderAnprRecognizeView(OpenShiftRequiredMixin, CrmRequiredMixin, View):
    def test_func(self) -> bool:
        return has_crm_access(self.request.user) and can_manage_orders(self.request.user)

    def post(self, request, *args, **kwargs):
        uploaded_photo = request.FILES.get("photo")
        if not uploaded_photo:
            return JsonResponse({"ok": False, "errors": ["Файл фото не передан."]}, status=400)
        try:
            result = OrderPhotoService.recognize_and_store_capture(
                user=request.user,
                uploaded_file=uploaded_photo,
            )
        except ValidationError as exc:
            return JsonResponse({"ok": False, "errors": list(exc.messages)}, status=400)
        return JsonResponse({"ok": True, "result": result.as_json()})


class OrderUpdateView(OpenShiftRequiredMixin, CrmRequiredMixin, FormView):
    form_class = OrderEditorForm
    template_name = "orders/order_form.html"
    order: Order

    def test_func(self) -> bool:
        return has_crm_access(self.request.user) and can_manage_orders(self.request.user)

    def dispatch(self, request, *args, **kwargs):
        self.order = get_object_or_404(
            orders_queryset_for_user(request.user),
            pk=kwargs["pk"],
        )
        if self.order.status not in Order.UNFINISHED_STATUSES:
            messages.error(request, "Закрытый, отменённый или возвращённый заказ нельзя редактировать.")
            return redirect("orders:detail", pk=self.order.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        o = self.order
        return {
            "client": o.client_id,
            "car": o.car_id,
            "box": o.box_id,
            "discount": o.discount_id,
            "comment": o.comment,
            "services": list(o.services.values_list("pk", flat=True)),
            "washers": list(o.washers.values_list("pk", flat=True)),
            "updated_at": o.updated_at,
        }

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["form_title"] = f"Редактирование заказа №{self.order.pk}"
        ctx["is_edit"] = True
        ctx["is_create"] = False
        ctx["order"] = self.order
        ctx["discount_reason_prefix"] = DISCOUNT_REASON_PREFIX
        ctx["discount_ids_requiring_reason"] = _discount_ids_requiring_reason()
        ctx["car_owners"] = dict(Car.objects.values_list("pk", "owner_id"))
        saved = {
            line.service_id: line.unit_price
            for line in self.order.order_services.all()
            if line.unit_price is not None
        }
        ctx.update(_service_pricing_context(ctx["form"], saved))
        return ctx

    def form_valid(self, form):
        posted_ts = form.cleaned_data.get("updated_at")
        self.order.refresh_from_db()
        if posted_ts and self.order.updated_at != posted_ts:
            messages.error(
                self.request,
                "Заказ был изменён другим пользователем. Откройте форму заново.",
            )
            return redirect("orders:update", pk=self.order.pk)
        try:
            OrderWorkflowService.update_order(
                order=self.order,
                user=self.request.user,
                client=form.cleaned_data["client"],
                car=form.cleaned_data["car"],
                box=form.cleaned_data["box"],
                discount=form.cleaned_data["discount"],
                comment=form.cleaned_data["comment"],
                service_ids=list(form.cleaned_data["services"].values_list("pk", flat=True)),
                washer_ids=list(form.cleaned_data["washers"].values_list("pk", flat=True)),
                custom_prices=form.cleaned_data.get("custom_prices"),
                car_class=form.cleaned_data.get("car_class_resolved"),
            )
        except ValidationError as e:
            for msg in e.messages:
                form.add_error(None, msg)
            return self.form_invalid(form)
        messages.success(self.request, "Заказ сохранён.")
        return redirect("orders:detail", pk=self.order.pk)


class OrderQuickTransitionView(OpenShiftRequiredMixin, CrmRequiredMixin, View):
    def post(self, request, pk: int):
        order = get_object_or_404(orders_queryset_for_user(request.user), pk=pk)
        new_status = request.POST.get("status_to")
        if not new_status:
            messages.error(request, "Выберите, что сделать с заказом.")
            return redirect("orders:list")

        try:
            OrderWorkflowService.transition_order_status(
                order=order,
                user=request.user,
                new_status=new_status,
            )
            messages.success(request, f"Заказ №{order.pk}: статус обновлён.")
        except ValidationError as e:
            for msg in e.messages:
                messages.error(request, msg)
        except PermissionDenied as e:
            messages.error(request, str(e) or "Недостаточно прав.")

        next_url = request.POST.get("next") or ""
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        return redirect("orders:list")


class OrderDelayReasonView(CrmRequiredMixin, View):
    def post(self, request, pk: int):
        order = get_object_or_404(orders_queryset_for_user(request.user), pk=pk)
        if not can_manage_orders(request.user):
            messages.error(request, "У вас нет прав записывать причину задержки.")
            return redirect("orders:detail", pk=order.pk)
        if order.status not in Order.UNFINISHED_STATUSES:
            messages.error(request, "Для завершённого заказа причина задержки не требуется.")
            return redirect("orders:detail", pk=order.pk)

        form = DelayReasonForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Укажите причину и комментарий.")
            return redirect("orders:detail", pk=order.pk)

        reason_code = form.cleaned_data["reason_code"]
        note = form.cleaned_data["note"].strip()
        AuditLog.objects.create(
            table_name="orders",
            record_id=order.pk,
            action="UPDATE",
            old_values={"status": order.status},
            new_values={"status": order.status, "delay_reason": reason_code},
            changed_by=request.user,
            comment=f"Причина задержки [{reason_code}]: {note}",
        )
        messages.success(request, "Причина задержки записана.")
        return redirect("orders:detail", pk=order.pk)


class OrderCancelView(OpenShiftRequiredMixin, CrmRequiredMixin, View):
    def post(self, request, pk: int):
        order = get_object_or_404(orders_queryset_for_user(request.user), pk=pk)
        form = CancelOrderForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Укажите причину отмены.")
            return redirect("orders:detail", pk=pk)
        try:
            OrderWorkflowService.cancel_order(order=order, user=request.user, reason=form.cleaned_data["reason"])
            messages.success(request, "Заказ отменён.")
        except ValidationError as e:
            for msg in e.messages:
                messages.error(request, msg)
        except PermissionDenied as e:
            messages.error(request, str(e) or "Недостаточно прав.")
        return redirect("orders:detail", pk=pk)


class WasherMyEarningsView(CrmRequiredMixin, TemplateView):
    """Закрытые заказы с оплатой в периоде — только назначенный мойщик, только его расчётная доля."""

    template_name = "orders/washer_earnings.html"

    def test_func(self) -> bool:
        return super().test_func() and is_washer(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        date_from, date_to, dt_from, dt_to = _washer_earnings_date_bounds(self.request)

        paid_order_ids = (
            Payment.for_revenue()
            .filter(
                paid_at__gte=dt_from,
                paid_at__lte=dt_to,
            )
            .exclude(order_id__isnull=True)
            .values_list("order_id", flat=True)
            .distinct()
        )
        orders = (
            orders_queryset_for_user(user)
            .filter(status=Order.Status.CLOSED, pk__in=paid_order_ids)
            .prefetch_related(
                Prefetch(
                    "payments",
                    queryset=Payment.for_revenue().order_by("paid_at"),
                )
            )
            .order_by("-updated_at", "-id")
        )
        rows: list[dict] = []
        total = Decimal("0")
        for o in orders:
            earn = order_washer_earnings_for_user(o, user)
            rows.append({"order": o, "earn": earn})
            total += earn

        ctx["date_from"] = date_from
        ctx["date_to"] = date_to
        ctx["rows"] = rows
        ctx["total_earn"] = total.quantize(Decimal("0.01"))
        return ctx


class ManagerMyEarningsView(CrmRequiredMixin, TemplateView):
    """Закрытые заказы с оплатой в периоде — только где пользователь указан как manager."""

    template_name = "orders/manager_earnings.html"

    def test_func(self) -> bool:
        return super().test_func() and (is_manager(self.request.user) or is_owner(self.request.user))

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        date_from, date_to, dt_from, dt_to = _washer_earnings_date_bounds(self.request)

        paid_order_ids = (
            Payment.for_revenue()
            .filter(paid_at__gte=dt_from, paid_at__lte=dt_to)
            .exclude(order_id__isnull=True)
            .values_list("order_id", flat=True)
            .distinct()
        )
        orders = (
            Order.objects.filter(
                status=Order.Status.CLOSED,
                pk__in=paid_order_ids,
                manager_id=user.pk,
            )
            .prefetch_related(
                Prefetch(
                    "payments",
                    queryset=Payment.for_revenue().order_by("paid_at"),
                )
            )
            .order_by("-updated_at", "-id")
        )
        rows: list[dict] = []
        total = Decimal("0")
        for o in orders:
            earn = order_manager_earnings_for_user(o, user)
            rows.append({"order": o, "earn": earn})
            total += earn

        ctx["date_from"] = date_from
        ctx["date_to"] = date_to
        ctx["rows"] = rows
        ctx["total_earn"] = total.quantize(Decimal("0.01"))
        return ctx
