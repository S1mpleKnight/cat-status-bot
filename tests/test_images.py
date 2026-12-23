"""Tests for sticker-sized image preparation."""

from io import BytesIO

from app.images import STICKER_MAX_BYTES, STICKER_SIZE, prepare_sticker_image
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
