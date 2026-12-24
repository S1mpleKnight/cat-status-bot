"""Tests for daily rolls, templates, and default seeding."""

import random
from pathlib import Path

import pytest
from app.db import reset_db_for_tests
from app.messages import render_template, validate_template
from app.rolls import get_or_create_roll, pick_weighted_cat, today_in_timezone
from app.seed import seed_defaults


@pytest.fixture
async def db(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "test.db")
    await database.init()
    await database.create_cat("Сонный кот", "спит", 1, None, True, 1)
    await database.create_cat("Охотник", "охотится", 1, None, True, 2)
    return database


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
