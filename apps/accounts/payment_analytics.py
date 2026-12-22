"""Агрегация выручки по способам оплаты."""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Count, Sum

from apps.payments.models import Payment

PAYMENT_TYPE_LABELS = {
    "cash": "Наличные",
    "card": "Карта",
    "transfer": "Перевод",
    "other": "Другое",
    "": "Не указано",
}


def payment_type_breakdown(payments_qs) -> list[dict]:
    rows = (
        payments_qs.values("payment_type")
        .annotate(revenue=Sum("amount"), payments_count=Count("id"))
        .order_by("-revenue")
    )
    out: list[dict] = []
    for row in rows:
        key = (row.get("payment_type") or "").strip()
        out.append(
            {
                "payment_type": key,
                "label": PAYMENT_TYPE_LABELS.get(key, key or "Другое"),
                "revenue": Decimal(str(row["revenue"] or 0)).quantize(Decimal("0.01")),
                "payments_count": row["payments_count"] or 0,
            }
        )
    return out
