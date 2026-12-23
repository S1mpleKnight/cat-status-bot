"""Validate and normalize uploaded cat images."""

from __future__ import annotations

import io
import uuid
from pathlib import Path

from PIL import Image

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def _suffix_from_magic(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _format_for_suffix(suffix: str) -> tuple[str, str]:
    if suffix == ".jpg":
        return "JPEG", "image/jpeg"
    if suffix == ".png":
        return "PNG", "image/png"
    if suffix == ".webp":
        return "WEBP", "image/webp"
    raise ValueError("Можно загрузить только JPG, PNG или WEBP.")


def save_validated_image(data: bytes, upload_dir: Path) -> str:
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Картинка больше 5 МБ.")
    if not data:
        raise ValueError("Пустой файл.")
    suffix = _suffix_from_magic(data)
    if suffix is None:
        raise ValueError("Можно загрузить только JPG, PNG или WEBP.")
    allowed_suffixes = set(ALLOWED_IMAGE_TYPES.values())
    if suffix not in allowed_suffixes:
        raise ValueError("Можно загрузить только JPG, PNG или WEBP.")

    pil_format, _content_type = _format_for_suffix(suffix)
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            if pil_format == "JPEG":
                if image.mode not in {"RGB", "L"}:
                    image = image.convert("RGB")
                save_kwargs = {"format": "JPEG", "quality": 90, "optimize": True}
            elif pil_format == "PNG":
                save_kwargs = {"format": "PNG", "optimize": True}
            else:
                save_kwargs = {"format": "WEBP", "quality": 90, "method": 6}
            buffer = io.BytesIO()
            image.save(buffer, **save_kwargs)
            out = buffer.getvalue()
    except OSError as exc:
        raise ValueError("Не удалось прочитать картинку.") from exc

    if len(out) > MAX_IMAGE_BYTES:
        raise ValueError("Картинка больше 5 МБ.")

    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{uuid.uuid4().hex}{suffix}"
    path.write_bytes(out)
    return str(path)
