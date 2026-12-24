"""Prepare uploaded pictures as WEBP card images or square stickers."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

STICKER_SIZE = 512
STICKER_MAX_BYTES = 512 * 1024
TARGET_BYTES = 120 * 1024
CARD_MAX_SIDE = 1280
MAX_LONG_SIDE = CARD_MAX_SIDE
CARD_WEBP_QUALITY = 86
WEBP_QUALITY = CARD_WEBP_QUALITY


def prepare_sticker_image(data: bytes) -> bytes:
    """Crop to a square and encode a 512px WEBP under the sticker size limit."""
    image = _open_image(data)
    square = _crop_square(image)
    sticker = square.resize(
        (STICKER_SIZE, STICKER_SIZE),
        Image.Resampling.LANCZOS,
    )
    return _encode_small_webp(sticker)


def prepare_card_image(data: bytes) -> bytes:
    """Encode a WEBP that keeps aspect ratio and never exceeds 1280px."""
    image = _open_image(data)
    fitted = _fit_long_side(image, CARD_MAX_SIDE)
    return _encode_card_webp(fitted)


def card_image_size(width: int, height: int) -> tuple[int, int]:
    """Return the output size after the card long-side limit."""
    long_side = max(width, height)
    if long_side <= CARD_MAX_SIDE:
        return width, height
    scale = CARD_MAX_SIDE / long_side
    return max(1, round(width * scale)), max(1, round(height * scale))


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


def _crop_square(image: Image.Image) -> Image.Image:
    width, height = image.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return image.crop((left, top, left + side, top + side))


def _fit_long_side(image: Image.Image, max_side: int) -> Image.Image:
    width, height = image.size
    if max(width, height) <= max_side:
        return image
    return image.resize(card_image_size(width, height), Image.Resampling.LANCZOS)


def _encode_card_webp(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="WEBP", quality=CARD_WEBP_QUALITY, method=6)
    return buffer.getvalue()


def _encode_small_webp(image: Image.Image) -> bytes:
    encoded = b""
    for quality in (82, 74, 66, 58, 50, 42):
        buffer = BytesIO()
        image.save(buffer, format="WEBP", quality=quality, method=6)
        encoded = buffer.getvalue()
        if len(encoded) <= TARGET_BYTES:
            return encoded
    if len(encoded) > STICKER_MAX_BYTES:
        raise ValueError("Не получилось сжать картинку до размера стикера.")
    return encoded
