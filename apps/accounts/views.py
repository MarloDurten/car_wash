from decimal import Decimal

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.db.models import Case, CharField, Count, DecimalField, F, Sum, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from datetime import datetime, time

from apps.accounts.csv_export import CsvExport
from apps.accounts.glossary import SECTIONS
from apps.accounts.margin_analytics import margin_summary
from apps.accounts.payment_analytics import payment_type_breakdown
from apps.accounts.rbac import can_manage_orders, has_crm_access, is_owner
from apps.payroll.services import AccrualService
from apps.orders.models import Order, OrderService, OrderWasher
from apps.payments.models import Payment
from apps.payroll.models import EmployeePayout
from apps.shifts.gate import shift_gate_mode
from apps.shifts.models import WorkShift
from apps.shifts.services import ShiftService


def _redirect_if_shift_required(request: HttpRequest) -> HttpResponse | None:
    if not request.user.is_authenticated or request.user.is_superuser:
        return None
    if not can_manage_orders(request.user):
        return None
    if shift_gate_mode() not in ("warn", "strict"):
        return None
    if ShiftService.get_open_shift() is not None:
        return None
    return redirect("shifts:open")


def home(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated and has_crm_access(request.user):
        if can_manage_orders(request.user):
            redirect_shift = _redirect_if_shift_required(request)
            if redirect_shift is not None:
                return redirect_shift
            return redirect("dashboard")
        return redirect("orders:list")
    return render(request, "home.html")


def dashboard(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated or not has_crm_access(request.user):
        return redirect("login")

    if not can_manage_orders(request.user):
        return redirect("orders:list")

    redirect_shift = _redirect_if_shift_required(request)
    if redirect_shift is not None:
        return redirect_shift

    open_shift = ShiftService.get_open_shift()
    now = timezone.now()

    if open_shift is not None:
        period_start = open_shift.opened_at
        orders_scope = Order.objects.filter(shift_id=open_shift.pk)
        revenue_label = "Выручка за смену"
        orders_label = "Заказы смены"
    else:
        period_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        orders_scope = Order.objects.filter(created_at__gte=period_start)
        revenue_label = "Выручка за сегодня"
        orders_label = "Заказы за сегодня"

    status_rows = orders_scope.values("status").annotate(c=Count("id"))
    status_stats = {row["status"]: row["c"] for row in status_rows}
    payments_scope = Payment.for_revenue().filter(
        paid_at__gte=period_start,
        paid_at__lte=now,
    )
    if open_shift is not None:
        payments_scope = payments_scope.filter(order__shift_id=open_shift.pk)
    revenue_today = payments_scope.aggregate(total=Sum("amount"))["total"] or 0
    closed_today = payments_scope.values("order_id").distinct().count()
    avg_check = (revenue_today / closed_today) if closed_today else 0
    payment_types = payment_type_breakdown(payments_scope)

    ready_orders_qs = Order.objects.select_related("client", "car", "box").filter(
        status=Order.Status.READY_FOR_PAYMENT,
    )
    recent_closed_qs = Order.objects.select_related("client", "car", "box").filter(
        status=Order.Status.CLOSED,
    )
    if open_shift is not None:
        ready_orders_qs = ready_orders_qs.filter(shift_id=open_shift.pk)
        recent_closed_qs = recent_closed_qs.filter(shift_id=open_shift.pk)
    ready_orders = ready_orders_qs.order_by("-updated_at")[:8]
    recent_closed = recent_closed_qs.order_by("-updated_at")[:8]

    ctx = {
        "open_shift": open_shift,
        "revenue_label": revenue_label,
        "orders_label": orders_label,
        "status_stats": status_stats,
        "revenue_today": revenue_today,
        "closed_today": closed_today,
        "avg_check": avg_check,
        "payment_types": payment_types,
        "ready_orders": ready_orders,
        "recent_closed": recent_closed,
    }
    if open_shift is not None:
        ctx["expected_revenue"] = ShiftService.expected_revenue_for_shift(open_shift)
        ctx["attendance"] = ShiftService.attendance_usernames(open_shift)
    return render(request, "dashboard.html", ctx)


def _parse_date(value: str | None):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _report_bounds(request: HttpRequest):
    by_shift = request.GET.get("by_shift") == "1"
    open_shift = ShiftService.get_open_shift() if by_shift else None

    if open_shift is not None:
        dt_from = open_shift.opened_at
        dt_to = timezone.now()
        if open_shift.status == WorkShift.Status.CLOSED and open_shift.closed_at:
            dt_to = open_shift.closed_at
        return open_shift.business_date, open_shift.business_date, dt_from, dt_to, open_shift, True

    today = timezone.localdate()
    date_from = _parse_date(request.GET.get("date_from")) or today
    date_to = _parse_date(request.GET.get("date_to")) or today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    dt_from = timezone.make_aware(datetime.combine(date_from, time.min))
    dt_to = timezone.make_aware(datetime.combine(date_to, time.max))
    return date_from, date_to, dt_from, dt_to, None, False


def _report_context(dt_from, dt_to, report_shift=None):
    # Выручка — по фактическим оплатам (не аннулированным). «Топ услуг» — по line_subtotal на закрытии, иначе прайс×кол-во.
    payments_qs = Payment.for_revenue().filter(paid_at__gte=dt_from, paid_at__lte=dt_to)
    if report_shift is not None:
        payments_qs = payments_qs.filter(order__shift_id=report_shift.pk)
    closed_order_ids = list(payments_qs.values_list("order_id", flat=True).distinct())

    box_stats = (
        Payment.objects.filter(id__in=payments_qs.values("id"), order_id__isnull=False)
        .values(box_name=F("order__box__name"))
        .annotate(revenue=Sum("amount"), orders=Count("order_id", distinct=True))
        .order_by("-revenue")
    )

    washer_stats = (
        OrderWasher.objects.filter(order_id__in=closed_order_ids)
        .values(username=F("washer__username"))
        .annotate(orders=Count("order_id", distinct=True))
        .order_by("-orders", "username")
    )

    line_expr = Coalesce(
        "line_subtotal",
        F("quantity") * Coalesce("unit_price", "service__price"),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )
    service_stats = (
        OrderService.objects.filter(order_id__in=closed_order_ids)
        .values(
            name=Case(
                When(service_name_at_close__gt="", then=F("service_name_at_close")),
                default=F("service__name"),
                output_field=CharField(),
            )
        )
        .annotate(
            qty=Sum("quantity"),
            gross=Sum(line_expr),
            orders=Count("order_id", distinct=True),
        )
        .order_by("-qty", "name")
    )

    payouts_qs = EmployeePayout.objects.for_analytics().filter(
        paid_at__gte=dt_from,
        paid_at__lte=dt_to,
    )
    advances_total_raw = payouts_qs.filter(
        payout_type=EmployeePayout.PayoutType.ADVANCE,
    ).aggregate(t=Sum("amount"))["t"]
    payroll_total_raw = payouts_qs.filter(
        payout_type=EmployeePayout.PayoutType.PAYROLL,
    ).aggregate(t=Sum("amount"))["t"]
    advances_total = Decimal(str(advances_total_raw or 0))
    payroll_total = Decimal(str(payroll_total_raw or 0))
    payout_rows = list(
        payouts_qs.values("employee__username", "payout_type")
        .annotate(total=Sum("amount"))
        .order_by("employee__username", "payout_type")
    )
    by_user: dict[str, dict[str, Decimal]] = {}
    for row in payout_rows:
        u = row.get("employee__username") or "—"
        bucket = by_user.setdefault(
            u,
            {"advances": Decimal("0"), "payroll": Decimal("0")},
        )
        t = row["total"] or Decimal("0")
        if row["payout_type"] == EmployeePayout.PayoutType.ADVANCE:
            bucket["advances"] += t
        else:
            bucket["payroll"] += t
    payout_employee_rows = [
        {"username": name, "advances": v["advances"], "payroll": v["payroll"]}
        for name, v in sorted(by_user.items(), key=lambda kv: (kv[0] or "").lower())
    ]
    staffing_cash_out = advances_total + payroll_total
    payment_types = payment_type_breakdown(payments_qs)
    accrual_rows = AccrualService.reconciliation_rows(dt_from, dt_to)
    accrued_total = sum((r["accrued"] for r in accrual_rows), Decimal("0"))

    return {
        "box_stats": list(box_stats),
        "washer_stats": list(washer_stats),
        "service_stats": list(service_stats),
        "total_revenue": payments_qs.aggregate(total=Sum("amount"))["total"] or 0,
        "total_closed_orders": len(closed_order_ids),
        "advances_total": advances_total,
        "payroll_total": payroll_total,
        "staffing_cash_out": staffing_cash_out,
        "payout_employee_rows": payout_employee_rows,
        "payment_types": payment_types,
        "accrued_total": accrued_total,
        "accrual_rows": accrual_rows,
    }


def reports(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated or not has_crm_access(request.user):
        return redirect("login")
    if not can_manage_orders(request.user):
        return redirect("orders:list")

    date_from, date_to, dt_from, dt_to, report_shift, by_shift = _report_bounds(request)
    ctx = _report_context(dt_from, dt_to, report_shift=report_shift)
    ctx["date_from"] = date_from
    ctx["date_to"] = date_to
    ctx["report_shift"] = report_shift
    ctx["by_shift"] = by_shift
    ctx["open_shift"] = ShiftService.get_open_shift()
    # Выплаты сотрудникам видит только владелец.
    ctx["show_payroll"] = is_owner(request.user)
    return render(request, "reports.html", ctx)


def reports_csv(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated or not has_crm_access(request.user):
        return redirect("login")
    if not can_manage_orders(request.user):
        return redirect("orders:list")

    date_from, date_to, dt_from, dt_to, report_shift, by_shift = _report_bounds(request)
    ctx = _report_context(dt_from, dt_to, report_shift=report_shift)

    writer = CsvExport(f"otchet_{date_from.isoformat()}_{date_to.isoformat()}.csv")
    writer.writerow(["Отчёт"])
    if by_shift and report_shift:
        writer.writerow(["Режим", f"смена №{report_shift.pk}"])
    writer.writerow(["С даты", date_from.isoformat()])
    writer.writerow(["По дату", date_to.isoformat()])
    writer.writerow(["Выручка", ctx["total_revenue"]])
    writer.writerow(["Закрытых заказов", ctx["total_closed_orders"]])
    writer.writerow([])

    writer.writerow(["По постам"])
    writer.writerow(["Пост", "Выручка", "Заказы"])
    for row in ctx["box_stats"]:
        writer.writerow([row.get("box_name") or "-", row["revenue"], row["orders"]])
    writer.writerow([])

    writer.writerow(["По мойщикам"])
    writer.writerow(["Мойщик", "Закрытые заказы"])
    for row in ctx["washer_stats"]:
        writer.writerow([row.get("username") or "-", row["orders"]])
    writer.writerow([])

    writer.writerow(["Услуги"])
    writer.writerow(["Услуга", "Кол-во", "Заказы", "На сумму"])
    for row in ctx["service_stats"]:
        writer.writerow([row.get("name") or "-", row["qty"], row["orders"], row["gross"]])
    writer.writerow([])

    if is_owner(request.user):
        writer.writerow(["Выплаты сотрудникам (по дате выплаты)"])
        writer.writerow(["Авансы всего", ctx["advances_total"]])
        writer.writerow(["Зарплата всего", ctx["payroll_total"]])
        writer.writerow(["Всего на персонал", ctx["staffing_cash_out"]])
        writer.writerow([])
        writer.writerow(["Сотрудник", "Авансы", "Зарплата"])
        for row in ctx["payout_employee_rows"]:
            writer.writerow([row["username"], row["advances"], row["payroll"]])
        writer.writerow([])
    writer.writerow(["Способ оплаты", "Сумма", "Оплат"])
    for row in ctx["payment_types"]:
        writer.writerow([row["label"], row["revenue"], row["payments_count"]])

    return writer.response


def glossary(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated or not has_crm_access(request.user):
        return redirect("login")
    return render(request, "glossary.html", {"sections": SECTIONS})


def margin_report(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated or not has_crm_access(request.user):
        return redirect("login")
    if not is_owner(request.user) and not request.user.is_superuser:
        return redirect("dashboard")

    date_from, date_to, dt_from, dt_to, report_shift, by_shift = _report_bounds(request)
    summary = margin_summary(dt_from, dt_to)
    return render(
        request,
        "margin_report.html",
        {
            "date_from": date_from,
            "date_to": date_to,
            "by_shift": by_shift,
            "report_shift": report_shift,
            "open_shift": ShiftService.get_open_shift(),
            **summary,
        },
    )


def pl_lite(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated or not has_crm_access(request.user):
        return redirect("login")
    if not is_owner(request.user) and not request.user.is_superuser:
        return redirect("dashboard")

    date_from, date_to, dt_from, dt_to, report_shift, by_shift = _report_bounds(request)
    ctx = _report_context(dt_from, dt_to, report_shift=report_shift)
    margin = margin_summary(dt_from, dt_to)
    revenue = Decimal(str(ctx["total_revenue"] or 0))
    cash_out = ctx["staffing_cash_out"]
    accrued = ctx["accrued_total"]
    operating_result = revenue - cash_out

    return render(
        request,
        "pl_lite.html",
        {
            "date_from": date_from,
            "date_to": date_to,
            "by_shift": by_shift,
            "report_shift": report_shift,
            "open_shift": ShiftService.get_open_shift(),
            "revenue": revenue,
            "staffing_cash_out": cash_out,
            "accrued_total": accrued,
            "operating_result": operating_result.quantize(Decimal("0.01")),
            "margin_after_fot": margin["margin_after_fot"],
            "fot_total": margin["fot_total"],
            "discount_total": margin["discount_total"],
        },
    )
