"""Prepare uploaded cat pictures as WEBP files that keep the original shape."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_LONG_SIDE = 1280
WEBP_QUALITY = 85


def prepare_card_image(data: bytes) -> bytes:
    """Convert an upload to WEBP, shrinking only when the long side exceeds 1280."""
    image = _open_image(data)
    fitted = _shrink_to_max_long_side(image)
    return _encode_webp(fitted)


def _open_image(data: bytes) -> Image.Image:
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except UnidentifiedImageError as exc:
        raise ValueError("Не удалось прочитать картинку.") from exc
    except OSError as exc:
        raise ValueError("Не удалось прочитать картинку.") from exc
    transposed = ImageOps.exif_transpose(image)
    if transposed.mode in {"RGB", "RGBA"}:
        return transposed
    if "A" in transposed.getbands():
        return transposed.convert("RGBA")
    return transposed.convert("RGB")


def _shrink_to_max_long_side(image: Image.Image) -> Image.Image:
    width, height = image.size
    long_side = max(width, height)
    if long_side <= MAX_LONG_SIDE:
        return image
    scale = MAX_LONG_SIDE / long_side
    new_size = (
        max(1, round(width * scale)),
        max(1, round(height * scale)),
    )
    return image.resize(new_size, Image.Resampling.LANCZOS)


def _encode_webp(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=6)
    return buffer.getvalue()
