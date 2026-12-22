from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError


@dataclass(slots=True)
class StoredPhoto:
    storage_key: str
    public_url: str


class PhotoStorageService:
    """Хранение фото заказа: object storage (S3/MinIO) или local fallback."""

    def __init__(self) -> None:
        self.backend = (getattr(settings, "ORDER_PHOTO_STORAGE_BACKEND", "s3") or "s3").lower()

    def upload_order_capture(
        self,
        *,
        content: bytes,
        content_type: str,
        original_filename: str,
    ) -> StoredPhoto:
        ext = _file_ext(original_filename, content_type)
        object_key = f"orders/captures/{uuid.uuid4().hex}{ext}"
        if self.backend == "local":
            return self._save_local(object_key=object_key, content=content)
        if self.backend == "s3":
            return self._save_s3(
                object_key=object_key,
                content=content,
                content_type=content_type or "application/octet-stream",
            )
        raise ImproperlyConfigured(
            f"Неподдерживаемый ORDER_PHOTO_STORAGE_BACKEND: {self.backend}"
        )

    def _save_local(self, *, object_key: str, content: bytes) -> StoredPhoto:
        media_root = Path(settings.MEDIA_ROOT)
        target = media_root / object_key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        media_url = settings.MEDIA_URL if settings.MEDIA_URL.endswith("/") else f"{settings.MEDIA_URL}/"
        return StoredPhoto(
            storage_key=object_key,
            public_url=urljoin(media_url, object_key),
        )

    def _save_s3(self, *, object_key: str, content: bytes, content_type: str) -> StoredPhoto:
        try:
            import boto3
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError as exc:
            raise ImproperlyConfigured("Для S3-хранилища установите пакет boto3.") from exc

        bucket = (getattr(settings, "ORDER_PHOTO_S3_BUCKET", "") or "").strip()
        endpoint = (getattr(settings, "ORDER_PHOTO_S3_ENDPOINT_URL", "") or "").strip() or None
        access_key = (getattr(settings, "ORDER_PHOTO_S3_ACCESS_KEY_ID", "") or "").strip()
        secret_key = (getattr(settings, "ORDER_PHOTO_S3_SECRET_ACCESS_KEY", "") or "").strip()
        region = (getattr(settings, "ORDER_PHOTO_S3_REGION", "") or "").strip() or None
        public_base = (getattr(settings, "ORDER_PHOTO_PUBLIC_BASE_URL", "") or "").strip()
        if not bucket:
            raise ImproperlyConfigured("Для S3-хранилища задайте ORDER_PHOTO_S3_BUCKET.")

        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
            region_name=region,
        )
        try:
            client.put_object(
                Bucket=bucket,
                Key=object_key,
                Body=content,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError) as exc:
            raise ValidationError("Не удалось сохранить фото.") from exc

        if public_base:
            base = public_base if public_base.endswith("/") else f"{public_base}/"
            public_url = urljoin(base, object_key)
        elif endpoint:
            normalized_endpoint = endpoint.rstrip("/")
            public_url = f"{normalized_endpoint}/{bucket}/{object_key}"
        else:
            public_url = f"https://{bucket}.s3.amazonaws.com/{object_key}"
        return StoredPhoto(storage_key=object_key, public_url=public_url)


def _file_ext(filename: str, content_type: str) -> str:
    name = (filename or "").lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        if name.endswith(ext):
            return ext
    if "png" in (content_type or ""):
        return ".png"
    if "webp" in (content_type or ""):
        return ".webp"
    return ".jpg"
