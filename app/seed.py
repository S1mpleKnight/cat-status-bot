"""Replace the old deck with the 32-cat catalog on first launch."""

from __future__ import annotations

import logging
from pathlib import Path

from app.catalog import DECK_CATALOG, MEMCAT_32
from app.config import get_settings
from app.db import Database, ForecastDraft, PhraseDraft, StatDraft

logger = logging.getLogger(__name__)


async def seed_defaults(db: Database) -> None:
    """Seed the 32-cat deck once, then leave later edits untouched."""
    if await db.catalog_is_current():
        return
    await db.apply_catalog_settings_migration()
    await db.delete_all_cats_and_rolls()
    seed_dir = get_settings().seed_image_dir
    for item in MEMCAT_32:
        image_path = None
        candidate = seed_dir / item["image"]
        if candidate.exists():
            image_path = str(candidate)
        else:
            logger.warning("Seed image missing: %s", candidate)
        phrases = [
            PhraseDraft(kind="main", body=item["phrase_main"], sort_order=10),
            *[
                PhraseDraft(kind="extra", body=body, sort_order=(index + 2) * 10)
                for index, body in enumerate(item["phrases_extra"])
            ],
        ]
        forecasts = [ForecastDraft(body=item["forecast"], sort_order=10)]
        stats = [
            StatDraft(
                stat_key=stat["stat_key"],
                label=stat["label"],
                emoji=stat["emoji"],
                min_percent=stat["min_percent"],
                max_percent=stat["max_percent"],
                sort_order=stat["sort_order"],
            )
            for stat in item["stats"]
        ]
        await db.create_cat(
            name=item["name"],
            description=item["character"],
            character=item["character"],
            catalog_no=item["catalog_no"],
            weight=1,
            image_path=image_path,
            enabled=True,
            sort_order=item["sort_order"],
            phrases=phrases,
            forecasts=forecasts,
            stats=stats,
        )
    await db.set_setting("deck_catalog", DECK_CATALOG)


def seed_image_path(filename: str) -> Path:
    return get_settings().seed_image_dir / filename
