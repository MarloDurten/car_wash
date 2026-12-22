"""Нормализация и проверка российского телефона и госномера (упрощённые правила для MVP)."""

from __future__ import annotations

import re
import uuid

from django.core.exceptions import ValidationError

# Телефон РФ: после нормализации 11 цифр, начинается с 7 (как в +7 …).
RU_PHONE_FULL_RE = re.compile(r"^7\d{10}$")

# Госномер РФ (упрощённо): буква + 3 цифры + 2 буквы + регион 2–3 цифры; буквы латиница из набора номера.
PLATE_RU_RE = re.compile(r"^[ABCEHKMOPTYX]\d{3}[ABCEHKMOPTYX]{2}\d{2,3}$", re.IGNORECASE)

# Транслитерация похожих кириллических букв в латиницу для проверки номера.
_CYR_PLATE_MAP = str.maketrans(
    {
        "А": "A",
        "В": "B",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "У": "Y",
        "Х": "X",
    }
)


def normalize_phone_ru(value: str) -> str:
    """Только цифры; 8XXXXXXXXXX → 7XXXXXXXXXX; 10 цифр без кода → добавить 7."""
    if not (value or "").strip():
        return ""
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    if len(digits) == 10:
        digits = "7" + digits
    if not RU_PHONE_FULL_RE.match(digits):
        raise ValidationError(
            "Проверьте телефон: после +7 или 8 должно быть 10 цифр. Если номер иностранный, выберите «Другой номер»."
        )
    return digits


def normalize_plate_ru(value: str) -> str:
    """Убираем пробелы, кириллицу в буквах номера приводим к латинице, верхний регистр."""
    s = (value or "").strip().upper()
    s = s.translate(_CYR_PLATE_MAP)
    s = re.sub(r"\s+", "", s)
    if not PLATE_RU_RE.match(s):
        raise ValidationError(
            "Проверьте госномер, пример: А123ВС77. "
            "Если номер иностранный или необычный, выберите «Другой номер»."
        )
    return s


def make_placeholder_plate() -> str:
    """Уникальный техномер, если реальный ГРЗ вынесен в комментарий."""
    return f"НР-{uuid.uuid4().hex[:12].upper()}"


def ensure_unique_placeholder_plate() -> str:
    """Генерирует техномер ГРЗ, гарантируя отсутствие коллизии в БД."""
    from apps.clients.models import Car

    for _ in range(40):
        candidate = make_placeholder_plate()
        if not Car.objects.filter(license_plate=candidate).exists():
            return candidate
    raise ValidationError("Не получилось сохранить машину без номера. Попробуйте ещё раз.")
