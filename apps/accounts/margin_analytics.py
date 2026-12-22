"""Управленческая аналитика: скидки vs ФОТ (BR-12)."""

from __future__ import annotations

from decimal import Decimal

from apps.orders.models import Order
from apps.orders.pricing import (
    order_discount_breakdown,
    order_manager_pool_effective,
    order_washer_pool_effective,
)
from apps.payments.models import Payment


def margin_summary(dt_from, dt_to) -> dict:
    order_ids = list(
        Payment.for_revenue()
        .filter(paid_at__gte=dt_from, paid_at__lte=dt_to)
        .exclude(order_id__isnull=True)
        .values_list("order_id", flat=True)
        .distinct()
    )
    orders = Order.objects.filter(pk__in=order_ids, status=Order.Status.CLOSED).prefetch_related(
        "order_services__service"
    )

    gross = Decimal("0")
    discount_total = Decimal("0")
    net = Decimal("0")
    manager_fot = Decimal("0")
    washer_fot = Decimal("0")

    for order in orders:
        sub, disc, total = order_discount_breakdown(order)
        gross += sub
        discount_total += disc
        net += total
        manager_fot += order_manager_pool_effective(order)
        washer_fot += order_washer_pool_effective(order)

    fot_total = manager_fot + washer_fot
    lost_margin = discount_total
    margin_after_fot = net - fot_total

    return {
        "orders_count": orders.count(),
        "gross_turnover": gross.quantize(Decimal("0.01")),
        "discount_total": discount_total.quantize(Decimal("0.01")),
        "net_revenue": net.quantize(Decimal("0.01")),
        "manager_fot": manager_fot.quantize(Decimal("0.01")),
        "washer_fot": washer_fot.quantize(Decimal("0.01")),
        "fot_total": fot_total.quantize(Decimal("0.01")),
        "lost_margin": lost_margin.quantize(Decimal("0.01")),
        "margin_after_fot": margin_after_fot.quantize(Decimal("0.01")),
    }
