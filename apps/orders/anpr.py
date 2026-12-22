from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from typing import Any
from urllib import error, request

from django.conf import settings
from django.core.exceptions import ValidationError

from .validators import normalize_plate_ru

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AnprRecognition:
    plate_raw: str
    plate_normalized: str
    confidence: float | None


class AnprClient:
    """Синхронный HTTP-клиент внешнего ANPR сервиса."""

    def __init__(self) -> None:
        self.enabled = bool(getattr(settings, "ANPR_ENABLED", False))
        self.api_url = (getattr(settings, "ANPR_API_URL", "") or "").strip()
        self.api_token = (getattr(settings, "ANPR_API_TOKEN", "") or "").strip()
        self.timeout_sec = int(getattr(settings, "ANPR_TIMEOUT_SEC", 8))

    def recognize(self, *, image_bytes: bytes, filename: str, content_type: str) -> AnprRecognition:
        if not self.enabled:
            return AnprRecognition(plate_raw="", plate_normalized="", confidence=None)
        if not self.api_url:
            raise ValidationError("Распознавание номеров не настроено. Введите номер вручную.")

        payload = json.dumps(
            {
                "filename": filename,
                "content_type": content_type,
                "image_base64": base64.b64encode(image_bytes).decode("ascii"),
                "encoding": "base64",
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"

        req = request.Request(self.api_url, data=payload, headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=self.timeout_sec) as resp:
                body = resp.read().decode("utf-8")
        except error.HTTPError as exc:
            logger.warning("anpr http %s: %s", exc.code, exc.read()[:180])
            raise ValidationError(
                "Не удалось распознать номер. Введите его вручную."
            ) from exc
        except error.URLError as exc:
            raise ValidationError("Распознавание номеров не отвечает. Введите номер вручную.") from exc
        except OSError as exc:  # в том числе таймаут чтения ответа
            raise ValidationError("Распознавание номеров не отвечает. Введите номер вручную.") from exc

        try:
            parsed = json.loads(body or "{}")
        except json.JSONDecodeError as exc:
            raise ValidationError("Не удалось распознать номер. Введите его вручную.") from exc

        plate_raw = _extract_plate(parsed)
        confidence = _extract_confidence(parsed)
        plate_normalized = _safe_normalize_plate(plate_raw)
        return AnprRecognition(
            plate_raw=plate_raw,
            plate_normalized=plate_normalized,
            confidence=confidence,
        )


def _extract_plate(payload: dict[str, Any]) -> str:
    for key in ("plate", "license_plate", "number"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    result = payload.get("result")
    if isinstance(result, dict):
        for key in ("plate", "license_plate", "number"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _extract_confidence(payload: dict[str, Any]) -> float | None:
    value = payload.get("confidence")
    if value is None and isinstance(payload.get("result"), dict):
        value = payload["result"].get("confidence")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _safe_normalize_plate(raw_plate: str) -> str:
    if not raw_plate:
        return ""
    try:
        return normalize_plate_ru(raw_plate)
    except ValidationError:
        return ""
