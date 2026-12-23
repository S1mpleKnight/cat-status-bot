from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.db import Cat, DailyRoll, Database


@dataclass(frozen=True)
class RollResult:
    roll: DailyRoll
    is_new: bool


def resolve_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def today_in_timezone(tz_name: str, now: Optional[datetime] = None) -> str:
    tz = resolve_timezone(tz_name)
    current = now.astimezone(tz) if now is not None else datetime.now(tz)
    return current.date().isoformat()


def pick_weighted_cat(cats: Sequence[Cat], rng: Optional[random.Random] = None) -> Cat:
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
    chat_title: Optional[str],
    user_id: int,
    username: Optional[str],
    display_name: str,
    rng: Optional[random.Random] = None,
) -> RollResult:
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
    except Exception:
        existing = await db.get_roll(chat_id, user_id, roll_date)
        if existing is not None:
            return RollResult(roll=existing, is_new=False)
        raise
