#!/usr/bin/env python3
"""Draw simple illustrated cat cards for the default statuses."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "app" / "seed_images"

CATS = [
    ("sleepy.png", (92, 74, 58), (232, 196, 154), (48, 38, 32), True),
    ("hunter.png", (46, 62, 48), (214, 164, 92), (28, 32, 24), False),
    ("philosopher.png", (62, 58, 82), (196, 186, 214), (36, 32, 48), False),
    ("chaos.png", (122, 52, 42), (242, 176, 92), (62, 28, 22), False),
    ("windowsill.png", (58, 92, 112), (232, 214, 176), (32, 48, 58), False),
    ("night.png", (22, 28, 48), (168, 176, 206), (12, 14, 24), False),
    ("diplomat.png", (86, 64, 52), (236, 206, 176), (48, 34, 28), False),
    ("barista.png", (74, 48, 36), (214, 168, 122), (40, 26, 20), False),
]


def draw_cat(
    filename: str,
    bg: tuple[int, int, int],
    fur: tuple[int, int, int],
    ink: tuple[int, int, int],
    sleepy: bool,
) -> None:
    image = Image.new("RGB", (512, 512), bg)
    draw = ImageDraw.Draw(image)
    draw.ellipse((36, 36, 476, 476), fill=tuple(min(255, c + 18) for c in bg))
    draw.polygon([(128, 210), (168, 78), (236, 188)], fill=fur)
    draw.polygon([(276, 188), (344, 78), (384, 210)], fill=fur)
    draw.polygon([(150, 196), (176, 108), (220, 188)], fill=(232, 164, 164))
    draw.polygon([(292, 188), (336, 108), (362, 196)], fill=(232, 164, 164))
    draw.ellipse((118, 150, 394, 430), fill=fur)
    if sleepy:
        draw.arc((176, 230, 236, 278), 20, 160, fill=ink, width=8)
        draw.arc((276, 230, 336, 278), 20, 160, fill=ink, width=8)
    else:
        draw.ellipse((186, 236, 226, 286), fill=ink)
        draw.ellipse((286, 236, 326, 286), fill=ink)
        draw.ellipse((198, 246, 212, 260), fill=(255, 255, 255))
        draw.ellipse((298, 246, 312, 260), fill=(255, 255, 255))
    draw.polygon([(256, 292), (238, 322), (274, 322)], fill=(196, 92, 92))
    draw.arc((214, 318, 256, 360), 20, 160, fill=ink, width=5)
    draw.arc((256, 318, 298, 360), 20, 160, fill=ink, width=5)
    draw.line((96, 292, 188, 308), fill=ink, width=3)
    draw.line((96, 322, 188, 322), fill=ink, width=3)
    draw.line((324, 308, 416, 292), fill=ink, width=3)
    draw.line((324, 322, 416, 322), fill=ink, width=3)
    OUT.mkdir(parents=True, exist_ok=True)
    image.save(OUT / filename, format="PNG")


def main() -> None:
    for item in CATS:
        draw_cat(*item)


if __name__ == "__main__":
    main()
