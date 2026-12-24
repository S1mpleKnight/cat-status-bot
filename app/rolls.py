"""Daily cat cards: one frozen snapshot per chat member until local midnight."""

from __future__ import annotations

import json
import logging
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiosqlite

from app.db import Cat, CatStat, DailyRoll, Database

logger = logging.getLogger(__name__)

COOLDOWN_DAYS = 3
STAT_COUNT = 5


@dataclass(frozen=True)
class RollResult:
    roll: DailyRoll
    is_new: bool


@dataclass(frozen=True)
class RollSnapshot:
    character_text: str
    phrase_main: str
    phrase_extra: str
    forecast_text: str
    stats_json: str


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


def cooldown_window_start(roll_date: str) -> str:
    """Return the first date whose rolls still block a cat on roll_date.

    A cat rolled on day D stays blocked on D+1 and D+2, and is available
    again on D+3. The window therefore starts two calendar days earlier.
    """
    current = date.fromisoformat(roll_date)
    return (current - timedelta(days=COOLDOWN_DAYS - 1)).isoformat()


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


def eligible_cats(cats: Sequence[Cat], blocked_ids: set[int]) -> list[Cat]:
    """Return enabled cats outside cooldown, or all enabled cats if none remain."""
    enabled = [cat for cat in cats if cat.enabled and cat.weight > 0]
    available = [cat for cat in enabled if cat.id not in blocked_ids]
    if available:
        return available
    return enabled


def format_stats_lines(stats_json: str) -> str:
    """Render frozen stats as lines like '😊 Настроение: 42%'."""
    try:
        payload = json.loads(stats_json or "[]")
    except json.JSONDecodeError:
        logger.warning("Invalid stats_json on a daily roll")
        return ""
    if not isinstance(payload, list):
        return ""
    lines: list[str] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        emoji = str(item.get("emoji", "")).strip()
        label = str(item.get("label", "")).strip()
        percent = item.get("percent", "")
        prefix = f"{emoji} " if emoji else ""
        lines.append(f"{prefix}{label}: {percent}%")
    return "\n".join(lines)


def _pick_text(items: Sequence[str], rng: random.Random) -> str:
    if not items:
        return ""
    return rng.choice(list(items))


def _roll_stat_percent(stat: CatStat, rng: random.Random) -> int:
    low = min(stat.min_percent, stat.max_percent)
    high = max(stat.min_percent, stat.max_percent)
    return rng.randint(low, high)


async def build_roll_snapshot(
    db: Database, cat: Cat, rng: random.Random | None = None
) -> RollSnapshot:
    """Freeze character, phrases, forecast, and stat percents for one roll."""
    picker = rng or random.Random()
    mains = [phrase.text for phrase in await db.list_cat_phrases(cat.id, "main")]
    extras = [phrase.text for phrase in await db.list_cat_phrases(cat.id, "extra")]
    forecasts = [forecast.text for forecast in await db.list_cat_forecasts(cat.id)]
    stats = (await db.list_cat_stats(cat.id))[:STAT_COUNT]
    frozen_stats = [
        {
            "emoji": stat.emoji,
            "label": stat.label,
            "percent": _roll_stat_percent(stat, picker),
        }
        for stat in stats
    ]
    phrase_main = _pick_text(mains, picker) or cat.description
    return RollSnapshot(
        character_text=cat.character,
        phrase_main=phrase_main,
        phrase_extra=_pick_text(extras, picker),
        forecast_text=_pick_text(forecasts, picker),
        stats_json=json.dumps(frozen_stats, ensure_ascii=False),
    )


async def get_or_create_roll(
    db: Database,
    *,
    chat_id: int,
    chat_title: str | None,
    user_id: int,
    username: str | None,
    display_name: str,
    rng: random.Random | None = None,
    now: datetime | None = None,
) -> RollResult:
    """Return today's roll for this chat member, creating it on first request."""
    tz_name = await db.get_setting("timezone", "GMT")
    roll_date = today_in_timezone(tz_name, now=now)
    existing = await db.get_roll(chat_id, user_id, roll_date)
    if existing is not None:
        return RollResult(roll=existing, is_new=False)

    cats = await db.list_cats(enabled_only=True)
    blocked_ids = await db.list_recent_cat_ids(
        chat_id,
        user_id,
        cooldown_window_start(roll_date),
        roll_date,
    )
    picker = rng or random.Random()
    cat = pick_weighted_cat(eligible_cats(cats, blocked_ids), rng=picker)
    snapshot = await build_roll_snapshot(db, cat, rng=picker)
    try:
        roll = await db.insert_roll(
            chat_id=chat_id,
            chat_title=chat_title,
            user_id=user_id,
            username=username,
            display_name=display_name,
            roll_date=roll_date,
            cat_id=cat.id,
            character_text=snapshot.character_text,
            phrase_main=snapshot.phrase_main,
            phrase_extra=snapshot.phrase_extra,
            forecast_text=snapshot.forecast_text,
            stats_json=snapshot.stats_json,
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
