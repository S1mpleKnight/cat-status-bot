"""Prepare uploaded pictures as small square Telegram sticker images."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

STICKER_SIZE = 512
STICKER_MAX_BYTES = 512 * 1024
TARGET_BYTES = 120 * 1024


def prepare_sticker_image(data: bytes) -> bytes:
    """Crop to a square and encode a 512px WEBP under the sticker size limit."""
    image = _open_image(data)
    square = _crop_square(image)
    sticker = square.resize(
        (STICKER_SIZE, STICKER_SIZE),
        Image.Resampling.LANCZOS,
    )
    return _encode_small_webp(sticker)


def _open_image(data: bytes) -> Image.Image:
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except UnidentifiedImageError as exc:
        raise ValueError("Не удалось прочитать картинку.") from exc
    except OSError as exc:
        raise ValueError("Не удалось прочитать картинку.") from exc
    transposed = ImageOps.exif_transpose(image)
    return transposed.convert("RGBA")


def _crop_square(image: Image.Image) -> Image.Image:
    width, height = image.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return image.crop((left, top, left + side, top + side))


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
