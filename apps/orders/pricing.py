from __future__ import annotations

import numbers
from decimal import Decimal


def line_unit_price(item) -> Decimal:
    """Цена единицы строки: вписанная в заказ (услуга «от»), иначе из прайса."""
    own = getattr(item, "unit_price", None)
    if own is not None:
        return Decimal(own)
    return Decimal(item.service.price or 0)


def _line_subtotal_and_employee_pools_gross(order) -> tuple[Decimal, Decimal, Decimal]:
    """
    База для % менеджера и мойщика — валовая сумма строк заказа (цена × кол-во).
    Скидку на заказ к долям применяет payroll_discount_factor, если у скидки так выбрано.
    """
    subtotal = Decimal("0")
    manager_pool = Decimal("0")
    washer_pool = Decimal("0")
    for item in order.order_services.all():
        price = line_unit_price(item)
        qty = Decimal(item.quantity or 0)
        m_cut = Decimal(getattr(item.service, "manager_cut", None) or 0)
        w_cut = Decimal(getattr(item.service, "washer_cut", None) or 0)
        line = price * qty
        subtotal += line
        manager_pool += line * (m_cut / Decimal("100"))
        washer_pool += line * (w_cut / Decimal("100"))
    return subtotal, manager_pool, washer_pool


def order_gross_subtotal_for_compensation(order) -> Decimal:
    subtotal, _, _ = _line_subtotal_and_employee_pools_gross(order)
    if subtotal <= 0:
        return Decimal("0.00")
    return subtotal.quantize(Decimal("0.01"))


def payroll_discount_factor(order) -> Decimal:
    """
    Во сколько раз уменьшаются доли сотрудников из-за скидки на заказ.
    1 — доли от полной цены. Меньше 1 — у скидки выбрано «от суммы после скидки».
    Постоянная скидка клиента доли не уменьшает.
    """
    discount = getattr(order, "discount", None)
    if discount is None or getattr(discount, "payroll_base", "gross") != "net":
        return Decimal("1")
    percent = getattr(discount, "percentage", None)
    if percent is None:
        return Decimal("1")
    factor = Decimal("1") - Decimal(percent) / Decimal("100")
    return max(factor, Decimal("0"))


def order_manager_compensation_pool_from_gross(order) -> Decimal:
    _, mgr, _ = _line_subtotal_and_employee_pools_gross(order)
    return (mgr * payroll_discount_factor(order)).quantize(Decimal("0.01"))


def order_washer_compensation_pool_from_gross(order) -> Decimal:
    _, _, wash = _line_subtotal_and_employee_pools_gross(order)
    return (wash * payroll_discount_factor(order)).quantize(Decimal("0.01"))


def order_discount_breakdown(order) -> tuple[Decimal, Decimal, Decimal]:
    """
    Возвращает (subtotal, discount_amount, total).
    Постоянная скидка клиента и скидка на заказ применяются последовательно к subtotal.
    """
    # Закрытый заказ должен читаться из финансового снимка. Иначе изменение
    # прайса или постоянной скидки клиента перепишет историческую маржу.
    snapshot_subtotal = getattr(order, "gross_subtotal_at_close", None)
    snapshot_discount = getattr(order, "discount_amount_at_close", None)
    snapshot_total = getattr(order, "total_at_close", None)
    if (
        snapshot_subtotal is not None
        and snapshot_discount is not None
        and snapshot_total is not None
    ):
        try:
            return (
                Decimal(snapshot_subtotal).quantize(Decimal("0.01")),
                Decimal(snapshot_discount).quantize(Decimal("0.01")),
                Decimal(snapshot_total).quantize(Decimal("0.01")),
            )
        except (TypeError, ValueError):
            # Совместимость с неполными legacy-записями и test doubles.
            pass

    subtotal, _, _ = _line_subtotal_and_employee_pools_gross(order)
    if subtotal <= 0:
        return Decimal("0"), Decimal("0"), Decimal("0")

    permanent_percent = Decimal("0")
    client = getattr(order, "client", None)
    if client is not None:
        pd = getattr(client, "permanent_discount", None)
        if isinstance(pd, (Decimal, int, float, str)) and not isinstance(pd, bool):
            try:
                permanent_percent = Decimal(str(pd or 0))
            except Exception:
                permanent_percent = Decimal("0")
        elif isinstance(pd, numbers.Real):
            permanent_percent = Decimal(str(pd))

    order_percent = Decimal("0")
    if order.discount and order.discount.percentage is not None:
        order_percent = Decimal(order.discount.percentage)

    after_permanent = subtotal * (Decimal("1") - permanent_percent / Decimal("100"))
    discount_amount = subtotal - after_permanent * (Decimal("1") - order_percent / Decimal("100"))
    total = subtotal - discount_amount
    if total < 0:
        total = Decimal("0")
    return (
        subtotal.quantize(Decimal("0.01")),
        discount_amount.quantize(Decimal("0.01")),
        total.quantize(Decimal("0.01")),
    )


def order_total_amount(order) -> Decimal:
    _, _, total = order_discount_breakdown(order)
    return total


def order_manager_earnings_for_user(order, user) -> Decimal:
    """Пул менеджера на заказе — менеджеру, указанному в order.manager."""
    if not order.manager_id or user.pk != order.manager_id:
        return Decimal("0.00")
    pool = order_manager_pool_effective(order)
    return pool.quantize(Decimal("0.01"))


def order_washer_pool_effective(order) -> Decimal:
    """Для закрытых заказов — зафиксированный снимок; иначе расчёт по текущему прайсу."""
    snap = getattr(order, "washer_pool_at_close", None)
    if snap is not None:
        return Decimal(snap).quantize(Decimal("0.01"))
    return order_washer_compensation_pool_from_gross(order)


def order_manager_pool_effective(order) -> Decimal:
    snap = getattr(order, "manager_pool_at_close", None)
    if snap is not None:
        return Decimal(snap).quantize(Decimal("0.01"))
    return order_manager_compensation_pool_from_gross(order)


def order_washer_earnings_for_user(order, user) -> Decimal:
    """
    Доля одного мойщика: пул заказа поровну между назначенными.
    """
    washers = list(order.washers.all())
    if not washers or user.pk not in {w.pk for w in washers}:
        return Decimal("0.00")
    n = len(washers)
    pool = order_washer_pool_effective(order)
    return (pool / Decimal(n)).quantize(Decimal("0.01"))
