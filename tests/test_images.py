"""Tests for sticker-sized and card image preparation."""

from io import BytesIO

from app.images import (
    CARD_MAX_SIDE,
    STICKER_MAX_BYTES,
    STICKER_SIZE,
    prepare_card_image,
    prepare_sticker_image,
)
from PIL import Image


def _jpeg_bytes(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), (196, 92, 38))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_prepare_sticker_image_makes_square_webp():
    prepared = prepare_sticker_image(_jpeg_bytes(900, 500))
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "WEBP"
        assert image.size == (STICKER_SIZE, STICKER_SIZE)
    assert len(prepared) <= STICKER_MAX_BYTES


def test_prepare_card_image_keeps_aspect_ratio_and_shrinks_long_side():
    prepared = prepare_card_image(_jpeg_bytes(2000, 1000))
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "WEBP"
        assert image.size == (CARD_MAX_SIDE, 640)


def test_prepare_card_image_does_not_upscale_or_crop_small_images():
    prepared = prepare_card_image(_jpeg_bytes(400, 300))
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "WEBP"
        assert image.size == (400, 300)


def test_prepare_card_image_keeps_portrait_ratio():
    prepared = prepare_card_image(_jpeg_bytes(980, 1307))
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "WEBP"
        assert max(image.size) == CARD_MAX_SIDE
        assert image.size[0] < image.size[1]
        assert image.size != (CARD_MAX_SIDE, CARD_MAX_SIDE)
