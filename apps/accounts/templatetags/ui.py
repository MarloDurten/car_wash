"""Как числа и телефоны выглядят на экране."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()
NBSP = "\u00a0"


@register.filter
def money(value):
    """2000.00 → «2 000 ₽», 99.50 → «99,50 ₽», пусто → «—»."""
    if value is None or value == "":
        return "—"
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return value
    text = f"{abs(amount):,.2f}".replace(",", NBSP).replace(".", ",")
    sign = "−" if amount < 0 else ""
    return f"{sign}{text.removesuffix(',00')}{NBSP}₽"


@register.filter
def minus(value):
    """Вычитаемая сумма: 300 → «−300 ₽», но 0 → «0 ₽»."""
    return money(-Decimal(str(value or 0)))


@register.filter
def phone(value):
    digits = str(value or "")
    if len(digits) == 11 and digits.isdigit() and digits[0] == "7":
        return f"+7{NBSP}{digits[1:4]}{NBSP}{digits[4:7]}-{digits[7:9]}-{digits[9:]}"
    return digits or "—"
