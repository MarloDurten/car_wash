"""
Загрузка прайса из Excel (.xls).

Берутся листы, где в строке заголовка есть колонки «1 класс» … «5 класс»; первая колонка — название услуги.
Цена «от 1000» становится минимальной ценой: итоговую менеджер вписывает в заказе.
Если у услуги одна цена на все классы (или заполнен только один класс), заводится одна услуга
для любого класса. Повторная загрузка обновляет цены, доли сотрудников не трогает.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Service

CLASS_HEADER = re.compile(r"^\s*([1-5])\s*класс\s*$", re.IGNORECASE)
FROM_PRICE = re.compile(r"^\s*от\s*([\d\s\u00a0.,]+)", re.IGNORECASE)
TYPOS = {"ощистка": "очистка", "хромированых": "хромированных"}
GROUPS = (
    ("Полировка и защита", ("предпродаж", "полиров", "покрыт", "воск", "полимер", "царапин")),
    ("Химчистка", ("химчистк",)),
    ("Мото и вело", ("мотоцикл", "велосипед")),
    ("Мойка", ("мойка", "ополаскивани", "комплекс", "продувка")),
    ("Чистка и уход", ("пылесос", "чистка", "очистка", "обработка", "чернение", "насеком", "дезинфекц")),
)


class PriceImportError(Exception):
    pass


@dataclass
class PriceRow:
    name: str
    group: str
    # класс (1..5) → (цена, цена «от»)
    prices: dict[int, tuple[Decimal, bool]] = field(default_factory=dict)

    def services(self) -> list[tuple[int | None, Decimal, bool]]:
        """Какие услуги завести: (класс или None для любого класса, цена, цена «от»)."""
        distinct = set(self.prices.values())
        if len(distinct) == 1:
            price, minimum = next(iter(distinct))
            return [(None, price, minimum)]
        return [(cls, price, minimum) for cls, (price, minimum) in sorted(self.prices.items())]


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    rows: int = 0
    sheets: list[str] = field(default_factory=list)


def clean_name(raw) -> str:
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    text = re.sub(r"\s*,\s*", ", ", text).strip(" ,")
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) > len(letters) * 0.6:
        text = text.lower()
    for wrong, right in TYPOS.items():
        text = re.sub(wrong, right, text, flags=re.IGNORECASE)
    return text[:1].upper() + text[1:]


def group_for(name: str) -> str:
    lowered = name.lower()
    for group, words in GROUPS:
        if any(word in lowered for word in words):
            return group
    return "Другое"


def parse_price(value) -> tuple[Decimal, bool] | None:
    """1200 → (1200, False); «от 17 000» → (17000, True); пусто или 0 → None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        amount = Decimal(str(value))
        return (amount.quantize(Decimal("0.01")), False) if amount > 0 else None
    text = str(value or "").strip()
    if not text:
        return None
    minimum = False
    match = FROM_PRICE.match(text)
    if match:
        text, minimum = match.group(1), True
    digits = re.sub(r"[\s\u00a0]", "", text).replace(",", ".")
    try:
        amount = Decimal(digits)
    except InvalidOperation:
        return None
    if amount <= 0:
        return None
    return amount.quantize(Decimal("0.01")), minimum


def read_rows(content: bytes) -> tuple[list[PriceRow], list[str]]:
    try:
        import xlrd
    except ImportError as exc:  # pragma: no cover
        raise PriceImportError("Не установлена библиотека xlrd. Запустите install.bat ещё раз.") from exc
    try:
        book = xlrd.open_workbook(file_contents=content)
    except Exception as exc:
        raise PriceImportError("Файл не читается. Нужен файл Excel в формате .xls.") from exc

    rows: list[PriceRow] = []
    sheets: list[str] = []
    for sheet in book.sheets():
        header_row = None
        columns: dict[int, int] = {}
        for r in range(sheet.nrows):
            found = {}
            for c in range(sheet.ncols):
                match = CLASS_HEADER.match(str(sheet.cell_value(r, c)))
                if match:
                    found[c] = int(match.group(1))
            if found:
                header_row, columns = r, found
                break
        if header_row is None:
            continue
        before = len(rows)
        for r in range(header_row + 1, sheet.nrows):
            name = clean_name(sheet.cell_value(r, 0))
            if not name:
                continue
            row = PriceRow(name=name[:120], group=group_for(name))
            for c, cls in columns.items():
                parsed = parse_price(sheet.cell_value(r, c))
                if parsed:
                    row.prices[cls] = parsed
            if row.prices:
                rows.append(row)
        if len(rows) > before:
            sheets.append(sheet.name)
    if not rows:
        raise PriceImportError("В файле не нашлось колонок «1 класс» … «5 класс» с ценами.")
    return rows, sheets


def parse_special_cuts(text: str) -> list[tuple[str, Decimal, Decimal]]:
    """Строки вида «Предпродажная подготовка: 10/30» → (часть названия, менеджер, мойщик)."""
    rules = []
    for number, line in enumerate((text or "").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^(.+?)\s*[:=]\s*(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\s*$", line)
        if not match:
            raise PriceImportError(f"Строка {number} особых долей не понятна. Пример: «Полировка: 10/30».")
        manager = Decimal(match.group(2).replace(",", "."))
        washer = Decimal(match.group(3).replace(",", "."))
        if manager > 100 or washer > 100:
            raise PriceImportError(f"Строка {number}: доля не может быть больше 100%.")
        rules.append((match.group(1).strip().lower(), manager, washer))
    return rules


def cuts_for(name: str, manager: Decimal, washer: Decimal, special) -> tuple[Decimal, Decimal]:
    lowered = name.lower()
    for part, special_manager, special_washer in special:
        if part in lowered:
            return special_manager, special_washer
    return manager, washer


@transaction.atomic
def apply_rows(
    rows: list[PriceRow],
    *,
    manager_cut: Decimal,
    washer_cut: Decimal,
    special=(),
    update_cuts: bool = False,
) -> ImportResult:
    result = ImportResult(rows=len(rows))
    for row in rows:
        manager, washer = cuts_for(row.name, manager_cut, washer_cut, special)
        for car_class, price, minimum in row.services():
            service = Service.objects.filter(name=row.name, car_class=car_class).order_by("id").first()
            if service is None:
                Service.objects.create(
                    name=row.name,
                    type_of_service=row.group,
                    car_class=car_class,
                    price=price,
                    price_is_minimum=minimum,
                    manager_cut=manager,
                    washer_cut=washer,
                )
                result.created += 1
                continue
            changes = {"price": price, "price_is_minimum": minimum, "type_of_service": row.group}
            if update_cuts:
                changes.update(manager_cut=manager, washer_cut=washer)
            dirty = [key for key, value in changes.items() if getattr(service, key) != value]
            if dirty:
                for key in dirty:
                    setattr(service, key, changes[key])
                service.save(update_fields=dirty)
                result.updated += 1
            else:
                result.unchanged += 1
    return result


def import_price_list(content: bytes, **options) -> ImportResult:
    rows, sheets = read_rows(content)
    result = apply_rows(rows, **options)
    result.sheets = sheets
    return result
