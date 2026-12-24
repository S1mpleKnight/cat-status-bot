#!/usr/bin/env python3
"""Normalize catalog source photos into app/seed_images/01.webp .. 32.webp."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.images import prepare_card_image  # noqa: E402

OUT = ROOT / "app" / "seed_images"
EXPECTED = [f"{index:02d}.webp" for index in range(1, 33)]


def convert_sources(source_dir: Path) -> None:
    """Convert numbered source images from a directory into seed WEBPs."""
    OUT.mkdir(parents=True, exist_ok=True)
    sources = [
        path
        for path in source_dir.iterdir()
        if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
    ]
    numbered = []
    for path in sources:
        stem = path.stem
        if stem.isdigit():
            numbered.append((int(stem), path))
    numbered.sort()
    if len(numbered) != 32:
        raise SystemExit(
            f"Expected 32 numbered source images named 01..32, found {len(numbered)}"
        )
    for index, source in numbered:
        prepared = prepare_card_image(source.read_bytes())
        (OUT / f"{index:02d}.webp").write_bytes(prepared)


def verify_seed_images() -> None:
    """Fail if any catalog seed image is missing."""
    missing = [name for name in EXPECTED if not (OUT / name).is_file()]
    if missing:
        raise SystemExit(f"Missing seed images: {', '.join(missing)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Directory with 32 source images in catalog order.",
    )
    args = parser.parse_args()
    if args.source_dir is not None:
        convert_sources(args.source_dir)
    verify_seed_images()


if __name__ == "__main__":
    main()
