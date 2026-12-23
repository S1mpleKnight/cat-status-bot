"""Daily cat rolls: one status per chat member until local midnight."""

from __future__ import annotations

import logging
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiosqlite

from app.db import Cat, DailyRoll, Database

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RollResult:
    roll: DailyRoll
    is_new: bool


def resolve_timezone(name: str) -> ZoneInfo:
    """Return a zoneinfo object, falling back to UTC for an unknown name."""
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        logger.warning("Unknown timezone %s; falling back to UTC", name)
        return ZoneInfo("UTC")


def today_in_timezone(tz_name: str, now: datetime | None = None) -> str:
    """Return the calendar date in the given timezone as YYYY-MM-DD."""
    tz = resolve_timezone(tz_name)
    current = now.astimezone(tz) if now is not None else datetime.now(tz)
    return current.date().isoformat()


def pick_weighted_cat(cats: Sequence[Cat], rng: random.Random | None = None) -> Cat:
    """Pick one enabled cat using integer weights."""
    enabled = [cat for cat in cats if cat.enabled and cat.weight > 0]
    if not enabled:
        raise ValueError("no enabled cats")
    picker = rng or random.Random()
    total = sum(cat.weight for cat in enabled)
    ticket = picker.uniform(0, total)
    cumulative = 0.0
    for cat in enabled:
        cumulative += cat.weight
        if ticket <= cumulative:
            return cat
    return enabled[-1]


async def get_or_create_roll(
    db: Database,
    *,
    chat_id: int,
    chat_title: str | None,
    user_id: int,
    username: str | None,
    display_name: str,
    rng: random.Random | None = None,
) -> RollResult:
    """Return today's roll for this chat member, creating it on first request."""
    tz_name = await db.get_setting("timezone", "Europe/Warsaw")
    roll_date = today_in_timezone(tz_name)
    existing = await db.get_roll(chat_id, user_id, roll_date)
    if existing is not None:
        return RollResult(roll=existing, is_new=False)

    cats = await db.list_cats(enabled_only=True)
    cat = pick_weighted_cat(cats, rng=rng)
    try:
        roll = await db.insert_roll(
            chat_id=chat_id,
            chat_title=chat_title,
            user_id=user_id,
            username=username,
            display_name=display_name,
            roll_date=roll_date,
            cat_id=cat.id,
        )
        return RollResult(roll=roll, is_new=True)
    except aiosqlite.IntegrityError:
        logger.info(
            "Concurrent roll for chat_id=%s user_id=%s; reusing stored cat",
            chat_id,
            user_id,
        )
        existing = await db.get_roll(chat_id, user_id, roll_date)
        if existing is not None:
            return RollResult(roll=existing, is_new=False)
        raise
