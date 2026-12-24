"""Tests for daily rolls, templates, and default seeding."""

import json
import random
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from app.db import reset_db_for_tests
from app.messages import (
    ALLOWED_PLACEHOLDERS,
    render_template,
    split_photo_caption,
    validate_template,
)
from app.rolls import (
    format_stats_lines,
    get_or_create_roll,
    pick_weighted_cat,
    today_in_timezone,
)
from app.seed import seed_defaults

GMT = ZoneInfo("GMT")


@pytest.fixture
async def db(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "test.db")
    await database.init()
    await database.create_cat("Сонный кот", "спит", 1, None, True, 1)
    await database.create_cat("Охотник", "охотится", 1, None, True, 2)
    return database


async def fill_card(database, cat_id: int, prefix: str) -> None:
    """Attach phrases, a forecast, and five stats to a cat."""
    await database.add_cat_phrase(cat_id, "main", f"{prefix} главная")
    await database.add_cat_phrase(cat_id, "extra", f"{prefix} доп-1")
    await database.add_cat_phrase(cat_id, "extra", f"{prefix} доп-2")
    await database.add_cat_forecast(cat_id, f"{prefix} прогноз")
    labels = [
        ("😊", "Настроение"),
        ("🍀", "Удача"),
        ("💤", "Сон"),
        ("🎯", "Фокус"),
        ("🍗", "Аппетит"),
    ]
    for index, (emoji, label) in enumerate(labels, start=1):
        await database.add_cat_stat(
            cat_id,
            min_percent=10,
            max_percent=20,
            label=label,
            emoji=emoji,
            sort_order=index,
        )


def at_day(day: int) -> datetime:
    return datetime(2026, 12, day, 12, 0, tzinfo=GMT)


async def roll_on(database, day: int, rng: random.Random, user_id: int = 7):
    return await get_or_create_roll(
        database,
        chat_id=-100,
        chat_title="Коты",
        user_id=user_id,
        username="ann",
        display_name="Ann",
        rng=rng,
        now=at_day(day),
    )


def test_today_in_timezone_uses_calendar_date():
    assert len(today_in_timezone("UTC")) == 10


@pytest.mark.asyncio
async def test_default_timezone_is_utc(db):
    assert await db.get_setting("timezone") == "UTC"


def test_render_template_escapes_user_input():
    text = render_template(
        "{user} — {cat}", {"user": "<b>Ann</b>", "cat": "Сонный кот"}
    )
    assert text == "&lt;b&gt;Ann&lt;/b&gt; — Сонный кот"


def test_validate_template_detects_unknown_fields():
    assert validate_template("Привет, {nickname}") == ["nickname"]
    assert validate_template("Привет, {user}") == []
    assert validate_template("{character} {phrase} {extra} {forecast} {stats}") == []
    assert {
        "user",
        "cat",
        "character",
        "phrase",
        "extra",
        "forecast",
        "stats",
        "description",
        "date",
        "chat",
        "count",
        "percent",
    } <= ALLOWED_PLACEHOLDERS


def test_split_photo_caption_keeps_short_cards():
    caption, follow_up = split_photo_caption("короткая карточка", "кот")
    assert caption == "короткая карточка"
    assert follow_up is None


def test_split_photo_caption_moves_long_cards():
    text = "я" * 1025
    caption, follow_up = split_photo_caption(text, "Сонный кот")
    assert caption == "Сонный кот"
    assert follow_up == text


@pytest.mark.asyncio
async def test_same_user_keeps_cat_for_the_day(db):
    first = await get_or_create_roll(
        db,
        chat_id=-100,
        chat_title="Коты",
        user_id=7,
        username="ann",
        display_name="Ann",
        rng=random.Random(1),
    )
    second = await get_or_create_roll(
        db,
        chat_id=-100,
        chat_title="Коты",
        user_id=7,
        username="ann",
        display_name="Ann",
        rng=random.Random(99),
    )
    assert first.is_new is True
    assert second.is_new is False
    assert first.roll.cat_id == second.roll.cat_id


@pytest.mark.asyncio
async def test_repeat_roll_returns_frozen_snapshot(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "snapshot.db")
    await database.init()
    sleepy = await database.create_cat(
        "Сонный кот",
        "спит",
        1,
        None,
        True,
        1,
        character="сонный характер",
    )
    hunter = await database.create_cat(
        "Охотник",
        "охотится",
        1,
        None,
        True,
        2,
        character="охотничий характер",
    )
    await fill_card(database, sleepy, "сон")
    await fill_card(database, hunter, "охота")

    first = await roll_on(database, 24, random.Random(1))
    await database.add_cat_phrase(first.roll.cat_id, "main", "новая главная")
    second = await roll_on(database, 24, random.Random(99))

    assert first.is_new is True
    assert second.is_new is False
    assert first.roll.cat_id == second.roll.cat_id
    assert first.roll.character_text == second.roll.character_text
    assert first.roll.character_text != ""
    assert first.roll.phrase_main == second.roll.phrase_main
    assert first.roll.phrase_extra == second.roll.phrase_extra
    assert first.roll.forecast_text == second.roll.forecast_text
    assert first.roll.stats_json == second.roll.stats_json
    extras = {
        phrase.body
        for phrase in await database.list_cat_phrases(first.roll.cat_id, "extra")
    }
    assert first.roll.phrase_extra in extras
    stats = json.loads(first.roll.stats_json)
    assert len(stats) == 5
    for item in stats:
        assert 10 <= item["percent"] <= 20
    rendered = format_stats_lines(first.roll.stats_json)
    assert rendered.splitlines()[0].endswith("%")
    assert "Настроение:" in rendered


@pytest.mark.asyncio
async def test_snapshot_keeps_stored_meme_text(db):
    cats = await db.list_cats()
    meme = "ну ты и кот, бля"
    await db.add_cat_phrase(cats[0].id, "main", meme)
    await db.add_cat_phrase(cats[1].id, "main", meme)
    result = await roll_on(db, 24, random.Random(1))
    assert result.roll.phrase_main == meme


@pytest.mark.asyncio
async def test_same_cat_is_blocked_for_two_days(db):
    await db.create_cat("Философ", "думает", 1, None, True, 3)
    first = await roll_on(db, 24, random.Random(1))
    blocked_id = first.roll.cat_id
    day_25 = await roll_on(db, 25, random.Random(2))
    day_26 = await roll_on(db, 26, random.Random(3))
    assert day_25.roll.cat_id != blocked_id
    assert day_26.roll.cat_id != blocked_id
    blocked_on_25 = await db.list_recent_cat_ids(-100, 7, "2026-12-23", "2026-12-25")
    blocked_on_26 = await db.list_recent_cat_ids(-100, 7, "2026-12-24", "2026-12-26")
    blocked_on_27 = await db.list_recent_cat_ids(-100, 7, "2026-12-25", "2026-12-27")
    assert blocked_id in blocked_on_25
    assert blocked_id in blocked_on_26
    assert blocked_id not in blocked_on_27


@pytest.mark.asyncio
async def test_same_cat_returns_on_the_third_day(db):
    cats = await db.list_cats()
    await db.update_cat(
        cats[1].id,
        cats[1].name,
        cats[1].description,
        cats[1].weight,
        cats[1].image_path,
        False,
        cats[1].sort_order,
    )
    first = await roll_on(db, 24, random.Random(1))
    await db.update_cat(
        cats[1].id,
        cats[1].name,
        cats[1].description,
        cats[1].weight,
        cats[1].image_path,
        True,
        cats[1].sort_order,
    )
    blocked_on_27 = await db.list_recent_cat_ids(-100, 7, "2026-12-25", "2026-12-27")
    day_27 = await roll_on(db, 27, random.Random(4))
    assert first.roll.cat_id == cats[0].id
    assert first.roll.cat_id not in blocked_on_27
    assert day_27.is_new is True


@pytest.mark.asyncio
async def test_cooldown_is_relaxed_when_every_cat_is_blocked(db):
    cats = await db.list_cats()
    await db.update_cat(
        cats[1].id,
        cats[1].name,
        cats[1].description,
        cats[1].weight,
        cats[1].image_path,
        False,
        cats[1].sort_order,
    )
    first = await roll_on(db, 24, random.Random(1))
    second = await roll_on(db, 25, random.Random(2))
    assert first.roll.cat_id == cats[0].id
    assert second.is_new is True
    assert second.roll.cat_id == cats[0].id


@pytest.mark.asyncio
async def test_different_chats_roll_independently(db):
    first = await get_or_create_roll(
        db,
        chat_id=1,
        chat_title="A",
        user_id=7,
        username="ann",
        display_name="Ann",
        rng=random.Random(1),
    )
    second = await get_or_create_roll(
        db,
        chat_id=2,
        chat_title="B",
        user_id=7,
        username="ann",
        display_name="Ann",
        rng=random.Random(2),
    )
    assert first.roll.chat_id != second.roll.chat_id
    stats = await db.stats_by_cat()
    assert sum(row["count"] for row in stats) == 2


@pytest.mark.asyncio
async def test_disabled_cats_are_not_picked(db):
    cats = await db.list_cats()
    await db.update_cat(
        cats[0].id,
        cats[0].name,
        cats[0].description,
        cats[0].weight,
        cats[0].image_path,
        False,
        cats[0].sort_order,
    )
    enabled = await db.list_cats(enabled_only=True)
    picked = pick_weighted_cat(enabled, rng=random.Random(0))
    assert picked.id == cats[1].id


@pytest.mark.asyncio
async def test_roll_fails_only_when_no_cat_is_enabled(db):
    cats = await db.list_cats()
    for cat in cats:
        await db.update_cat(
            cat.id,
            cat.name,
            cat.description,
            cat.weight,
            cat.image_path,
            False,
            cat.sort_order,
        )
    with pytest.raises(ValueError, match="no enabled cats"):
        await roll_on(db, 24, random.Random(1))


@pytest.mark.asyncio
async def test_default_card_templates_use_snapshot_fields(db):
    first = await db.get_template("first_roll")
    board = await db.get_template("chat_board_line")
    assert "{cat}" in first
    assert "{character}" in first
    assert "{phrase}" in first
    assert "{extra}" in first
    assert "{forecast}" in first
    assert "{stats}" in first
    assert board == "{user} — {cat}"
    assert "{extra}" in await db.get_template("repeat_roll")


@pytest.mark.asyncio
async def test_seed_fills_empty_deck(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "seed.db")
    await database.init()
    await seed_defaults(database)
    cats = await database.list_cats()
    assert len(cats) == 32
    assert cats[0].catalog_no == 1
    assert cats[0].phrases
    assert cats[0].forecasts
    assert cats[0].stats
