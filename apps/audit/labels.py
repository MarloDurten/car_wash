"""Журнал действий человеческими словами вместо имён таблиц и полей базы."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from apps.accounts.templatetags.ui import money

TABLES = {
    "orders": "Заказ",
    "order_services": "Услуги в заказе",
    "order_washers": "Мойщики в заказе",
    "payments": "Оплата",
    "clients": "Клиент",
    "cars": "Машина",
    "services": "Услуга и цена",
    "work_shifts": "Смена",
    "shift_attendance": "Кто работает в смене",
    "cash_operations": "Касса",
    "employee_payouts": "Выплата сотруднику",
    "employee_payout_accrual_lines": "Оплаченные заказы",
}
ACTIONS = {"INSERT": "Добавлено", "UPDATE": "Изменено", "DELETE": "Удалено"}

FIELDS = {
    "status": "Статус",
    "manager_id": "Менеджер",
    "discount_id": "Скидка",
    "comment": "Комментарий",
    "client_id": "Клиент",
    "car_id": "Машина",
    "box_id": "Пост",
    "shift_id": "Смена",
    "amount": "Сумма",
    "price": "Цена",
    "unit_price": "Цена в заказе",
    "car_class": "Класс машины",
    "price_is_minimum": "Цена «от»",
    "payroll_base": "Доли сотрудников считаются",
    "manager_cut": "Доля менеджера, %",
    "washer_cut": "Доля мойщика, %",
    "name": "Название",
    "full_name": "Имя",
    "phone": "Телефон",
    "permanent_discount": "Постоянная скидка, %",
    "license_plate": "Номер машины",
    "model": "Марка и модель",
    "payment_type": "Как заплатили",
    "is_voided": "Отменено",
    "service_id": "Услуга",
    "washer_id": "Мойщик",
    "employee_id": "Кому",
    "user_id": "Сотрудник",
    "operation_type": "Что сделали",
    "payout_type": "Что выдали",
    "actual_cash": "Посчитали в кассе",
    "variance": "Расхождение",
}
STATUSES = {
    "pending": "Ожидает",
    "in_progress": "В работе",
    "ready_for_payment": "Готов к оплате",
    "closed": "Закрыт",
    "cancelled": "Отменён",
    "refunded": "Деньги возвращены",
    "open": "Открыта",
}
PAYMENT_TYPES = {"cash": "Наличные", "card": "Карта", "transfer": "Перевод", "other": "Другое"}
CODES = {
    "status": STATUSES,
    "payment_type": PAYMENT_TYPES,
    "operation_type": {
        "opening": "Размен на начало смены",
        "deposit": "Положили в кассу",
        "withdrawal": "Забрали выручку",
        "expense": "Расход из кассы",
    },
    "payout_type": {"advance": "Аванс", "payroll": "Зарплата"},
}
# Что показать о новой или удалённой записи: остальное видно в самом заказе.
SHOW_ON_CREATE = (
    "service_id", "washer_id", "user_id", "employee_id", "operation_type", "payout_type",
    "amount", "payment_type", "name", "full_name", "license_plate", "price",
)
MONEY_FIELDS = {"amount", "price", "unit_price", "actual_cash", "variance"}

# Служебные приметки в начале комментария: в базе нужны для поиска, на экране мешают.
AUTO_COMMENT = "Автоматический аудит"
DISCOUNT_REASON = "DISCOUNT_REASON:"
DELAY_CODES = {
    "queue": "очередь",
    "client_late": "клиент задерживается",
    "technical": "техническая причина",
    "staff": "не хватает людей",
    "other": "другое",
}


def table_label(name: str) -> str:
    return TABLES.get(name, name)


def action_label(name: str) -> str:
    return ACTIONS.get(name, name)


def comment_text(comment: str) -> str:
    text = (comment or "").strip()
    if text.startswith(AUTO_COMMENT):
        return ""
    if text.startswith(DISCOUNT_REASON):
        return "Причина скидки: " + text[len(DISCOUNT_REASON):].strip()
    if text == "ANPR photo attached to order":
        return "К заказу прикреплено фото"
    for code, label in DELAY_CODES.items():
        text = text.replace(f"[{code}]", f"({label})")
    return text


def _same(old, new) -> bool:
    if old == new:
        return True
    try:
        return Decimal(str(old)) == Decimal(str(new))
    except (InvalidOperation, ValueError):
        return False


def _value(field: str, value, names: dict) -> str:
    if value is None or value == "":
        return "пусто"
    if field in CODES:
        return CODES[field].get(value, str(value))
    if isinstance(value, bool):
        return "да" if value else "нет"
    if field in MONEY_FIELDS:
        return str(money(value))
    if field.endswith("_id"):
        return names.get(field, {}).get(value) or f"№{value}"
    return str(value)


def change_lines(entry, names: dict | None = None) -> list[str]:
    """«Статус: Ожидает → В работе» — только то, что действительно изменилось."""
    names = names or {}
    old, new = entry.old_values or {}, entry.new_values or {}
    if entry.table_name == "order_services" and entry.action == "UPDATE":
        name = names.get("service_id", {}).get(new.get("service_id"), "Услуга")
        return [f"{name}: цена сохранена при оплате"]
    lines = []
    for field, label in FIELDS.items():
        if entry.action == "UPDATE":
            if field in old and field in new and not _same(old[field], new[field]):
                if field == "status" and entry.table_name == "work_shifts":
                    lines.append("Смена закрыта" if new[field] == "closed" else "Смена открыта")
                    continue
                lines.append(f"{label}: {_value(field, old[field], names)} → {_value(field, new[field], names)}")
        elif field in SHOW_ON_CREATE:
            data = new if entry.action == "INSERT" else old
            if data.get(field) not in (None, ""):
                if field == "amount" and entry.table_name == "payments" and data.get("is_refund"):
                    lines.append("Деньги возвращены клиенту")
                lines.append(f"{label}: {_value(field, data[field], names)}")
    return lines
