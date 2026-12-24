"""Tests for card image preparation."""

from io import BytesIO

from app.images import MAX_LONG_SIDE, prepare_card_image
from PIL import Image


def _jpeg_bytes(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), (196, 92, 38))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_prepare_card_image_keeps_aspect_ratio_as_webp():
    prepared = prepare_card_image(_jpeg_bytes(900, 500))
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "WEBP"
        assert image.size == (900, 500)


def test_prepare_card_image_shrinks_only_when_long_side_exceeds_limit():
    prepared = prepare_card_image(_jpeg_bytes(2000, 1000))
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "WEBP"
        assert image.size == (MAX_LONG_SIDE, MAX_LONG_SIDE // 2)


def test_prepare_card_image_never_upscales():
    prepared = prepare_card_image(_jpeg_bytes(120, 80))
    with Image.open(BytesIO(prepared)) as image:
        assert image.size == (120, 80)
