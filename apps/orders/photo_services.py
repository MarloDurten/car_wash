from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.clients.models import Car

from .anpr import AnprClient
from .models import Order, OrderPhotoMeta
from .photo_storage import PhotoStorageService
from .validators import normalize_plate_ru

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PhotoRecognitionResult:
    photo_token: str
    photo_url: str
    plate_raw: str
    plate: str
    confidence: float | None
    matched: bool
    client_id: int | None
    car_id: int | None
    client_name: str
    car_model: str
    car_class: str
    autofill_mode: str

    def as_json(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.confidence is None:
            payload["confidence"] = None
        return payload


def get_photo_meta_db_alias() -> str:
    return "photo_meta" if "photo_meta" in settings.DATABASES else "default"


def _plate_for_lookup(*, plate_raw: str, plate_normalized: str) -> str:
    if plate_normalized:
        return plate_normalized
    raw = (plate_raw or "").strip()
    if not raw:
        return ""
    try:
        return normalize_plate_ru(raw)
    except ValidationError:
        return raw.upper()


def _autofill_mode(*, matched: bool, plate: str) -> str:
    if matched:
        return "existing"
    if (plate or "").strip():
        return "new_client"
    return "none"


class OrderPhotoService:
    @staticmethod
    def recognize_and_store_capture(*, user, uploaded_file) -> PhotoRecognitionResult:
        started = time.monotonic()
        content = uploaded_file.read()
        _validate_uploaded_photo(content=content, content_type=uploaded_file.content_type)

        storage = PhotoStorageService()
        stored = storage.upload_order_capture(
            content=content,
            content_type=uploaded_file.content_type or "application/octet-stream",
            original_filename=uploaded_file.name or "",
        )

        recognition = AnprClient().recognize(
            image_bytes=content,
            filename=uploaded_file.name or "",
            content_type=uploaded_file.content_type or "application/octet-stream",
        )
        min_conf = float(getattr(settings, "ANPR_MIN_CONFIDENCE", 0.0))
        if recognition.confidence is not None and recognition.confidence < min_conf:
            recognition = recognition.__class__(
                plate_raw=recognition.plate_raw,
                plate_normalized="",
                confidence=recognition.confidence,
            )
        matched_car = None
        lookup_plate = _plate_for_lookup(
            plate_raw=recognition.plate_raw,
            plate_normalized=recognition.plate_normalized,
        )
        if lookup_plate:
            matched_car = Car.objects.select_related("owner").filter(
                license_plate=lookup_plate
            ).first()

        token = str(uuid.uuid4())
        alias = get_photo_meta_db_alias()
        try:
            OrderPhotoMeta.objects.using(alias).create(
                photo_token=token,
                order_id=None,
                storage_key=stored.storage_key,
                public_url=stored.public_url,
                plate_raw=recognition.plate_raw,
                plate_normalized=lookup_plate or recognition.plate_normalized,
                confidence=_to_decimal(recognition.confidence),
                captured_at=timezone.now(),
                created_by_id=getattr(user, "pk", None),
                source="anpr",
                is_confirmed=False,
            )
        except DatabaseError as exc:
            raise ValidationError(
                "Не удалось сохранить фото. Оформите заказ без него."
            ) from exc
        resolved_plate = lookup_plate or recognition.plate_normalized
        autofill_mode = _autofill_mode(matched=bool(matched_car), plate=resolved_plate)
        result = PhotoRecognitionResult(
            photo_token=token,
            photo_url=stored.public_url,
            plate_raw=recognition.plate_raw,
            plate=resolved_plate,
            confidence=recognition.confidence,
            matched=bool(matched_car),
            client_id=getattr(getattr(matched_car, "owner", None), "pk", None),
            car_id=getattr(matched_car, "pk", None),
            client_name=getattr(getattr(matched_car, "owner", None), "full_name", "") or "",
            car_model=getattr(matched_car, "model", "") or "",
            car_class=getattr(matched_car, "category", "") or "",
            autofill_mode=autofill_mode,
        )
        logger.info(
            "anpr_recognition completed user_id=%s matched=%s confidence=%s duration_ms=%s",
            getattr(user, "pk", None),
            result.matched,
            result.confidence,
            int((time.monotonic() - started) * 1000),
        )
        return result

    @staticmethod
    @transaction.atomic
    def attach_photo_to_order(
        *,
        order: Order,
        photo_token: str,
        acting_user,
        source: str,
    ) -> None:
        token = (photo_token or "").strip()
        if not token:
            return
        alias = get_photo_meta_db_alias()
        try:
            photo = (
                OrderPhotoMeta.objects.using(alias)
                .select_for_update()
                .filter(photo_token=token)
                .first()
            )
        except DatabaseError as exc:
            raise ValidationError("Не удалось прикрепить фото.") from exc
        if not photo:
            raise ValidationError("Фото не найдено. Сделайте его ещё раз.")
        if photo.order_id and photo.order_id != order.pk:
            raise ValidationError("Фото уже привязано к другому заказу.")

        photo.order_id = order.pk
        photo.source = source or photo.source or "manual"
        photo.is_confirmed = True
        photo.save(
            using=alias,
            update_fields=["order_id", "source", "is_confirmed", "updated_at"],
        )

        urls = list(order.photo_urls or [])
        if photo.public_url not in urls:
            urls.append(photo.public_url)
            order.photo_urls = urls
            order.save(update_fields=["photo_urls", "updated_at"])

        AuditLog.objects.create(
            table_name="orders",
            record_id=order.pk,
            action="UPDATE",
            old_values={"photo_urls": []},
            new_values={
                "photo_urls": order.photo_urls,
                "source": photo.source,
                "plate": photo.plate_normalized,
                "confidence": float(photo.confidence) if photo.confidence is not None else None,
            },
            changed_by=acting_user,
            comment="К заказу прикреплено фото",
        )

    @staticmethod
    def photos_for_order(*, order_id: int) -> list[OrderPhotoMeta]:
        alias = get_photo_meta_db_alias()
        try:
            return list(
                OrderPhotoMeta.objects.using(alias)
                .filter(order_id=order_id, is_confirmed=True)
                .order_by("-captured_at")
            )
        except DatabaseError:
            return []


def _validate_uploaded_photo(*, content: bytes, content_type: str | None) -> None:
    max_mb = int(getattr(settings, "ORDER_PHOTO_MAX_SIZE_MB", 8))
    if not content:
        raise ValidationError("Фото не передано.")
    if len(content) > max_mb * 1024 * 1024:
        raise ValidationError(f"Фото превышает лимит {max_mb} МБ.")
    ctype = (content_type or "").lower()
    if not ctype.startswith("image/"):
        raise ValidationError("Поддерживаются только изображения.")


def _to_decimal(value: float | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.0001"))
    except Exception:
        return None
