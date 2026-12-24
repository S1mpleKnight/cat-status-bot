"""Validate uploaded cat images and save them as WEBP files."""

from __future__ import annotations

import uuid
from pathlib import Path

from app.images import prepare_card_image, prepare_sticker_image

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def suffix_from_magic(data: bytes) -> str | None:
    """Return a suffix when the bytes look like JPEG, PNG, or WEBP."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def validate_image_bytes(data: bytes) -> None:
    """Reject empty, oversized, or non-image uploads using magic bytes."""
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Картинка больше 5 МБ.")
    if not data:
        raise ValueError("Пустой файл.")
    suffix = suffix_from_magic(data)
    if suffix is None or suffix not in set(ALLOWED_IMAGE_TYPES.values()):
        raise ValueError("Можно загрузить только JPG, PNG или WEBP.")


def save_sticker_upload(data: bytes, upload_dir: Path) -> str:
    """Validate the upload, convert it to a 512px WEBP sticker, and save it."""
    validate_image_bytes(data)
    prepared = prepare_sticker_image(data)
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{uuid.uuid4().hex}.webp"
    path.write_bytes(prepared)
    return str(path)


def save_card_upload(data: bytes, upload_dir: Path) -> str:
    """Validate the upload, keep its proportions as WEBP, and save it."""
    validate_image_bytes(data)
    prepared = prepare_card_image(data)
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{uuid.uuid4().hex}.webp"
    path.write_bytes(prepared)
    return str(path)
