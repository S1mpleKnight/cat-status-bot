"""Tests for catalog migration, deck replacement, and nested cat storage."""

from pathlib import Path

import aiosqlite
import pytest
from app.catalog import DECK_CATALOG, MEMCAT_32
from app.db import (
    OLD_DEFAULT_TEMPLATES,
    ForecastDraft,
    PhraseDraft,
    StatDraft,
    reset_db_for_tests,
)
from app.seed import seed_defaults

OLD_SCHEMA = """
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE cats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    weight INTEGER NOT NULL DEFAULT 1,
    image_path TEXT,
    telegram_file_id TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE daily_rolls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    chat_title TEXT,
    user_id INTEGER NOT NULL,
    username TEXT,
    display_name TEXT NOT NULL,
    roll_date TEXT NOT NULL,
    cat_id INTEGER NOT NULL,
    rolled_at TEXT NOT NULL,
    UNIQUE (chat_id, user_id, roll_date)
);
CREATE TABLE message_templates (
    key TEXT PRIMARY KEY,
    body TEXT NOT NULL
);
"""


async def _write_legacy_db(
    path: Path,
    *,
    timezone: str,
    first_roll: str,
    extra_setting: tuple[str, str] | None = None,
) -> None:
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(OLD_SCHEMA)
        await conn.execute(
            "INSERT INTO settings(key, value) VALUES ('timezone', ?)",
            (timezone,),
        )
        await conn.execute(
            "INSERT INTO settings(key, value) VALUES ('bot_title', 'Старый бот')"
        )
        if extra_setting is not None:
            await conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?)",
                extra_setting,
            )
        for key, body in OLD_DEFAULT_TEMPLATES.items():
            stored = first_roll if key == "first_roll" else body
            await conn.execute(
                "INSERT INTO message_templates(key, body) VALUES (?, ?)",
                (key, stored),
            )
        await conn.execute(
            """
            INSERT INTO cats(
                name, description, weight, image_path, enabled, sort_order, created_at
            ) VALUES ('Сонный кот', 'спит', 3, 'sleepy.png', 1, 10, '2024-01-01')
            """
        )
        await conn.execute(
            """
            INSERT INTO daily_rolls(
                chat_id, chat_title, user_id, username, display_name,
                roll_date, cat_id, rolled_at
            ) VALUES (1, 'chat', 7, 'ann', 'Ann', '2024-01-01', 1, '2024-01-01')
            """
        )
        await conn.commit()


@pytest.mark.asyncio
async def test_migration_adds_nested_schema_and_snapshot_columns(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    await _write_legacy_db(
        db_path,
        timezone="GMT",
        first_roll=OLD_DEFAULT_TEMPLATES["first_roll"],
    )
    database = reset_db_for_tests(db_path)
    await database.init()
    async with database.connect() as conn:
        cat_columns = {
            row["name"]
            for row in await (await conn.execute("PRAGMA table_info(cats)")).fetchall()
        }
        roll_columns = {
            row["name"]
            for row in await (
                await conn.execute("PRAGMA table_info(daily_rolls)")
            ).fetchall()
        }
        tables = {
            row["name"]
            for row in await (
                await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()
        }
    assert {"character", "catalog_no"} <= cat_columns
    assert {
        "character_text",
        "phrase_main",
        "phrase_extra",
        "forecast_text",
        "stats_json",
    } <= roll_columns
    assert {"cat_phrases", "cat_forecasts", "cat_stats"} <= tables


@pytest.mark.asyncio
async def test_one_time_replacement_seeds_32_cats_and_clears_rolls(tmp_path: Path):
    db_path = tmp_path / "replace.db"
    await _write_legacy_db(
        db_path,
        timezone="GMT",
        first_roll=OLD_DEFAULT_TEMPLATES["first_roll"],
    )
    database = reset_db_for_tests(db_path)
    await database.init()
    await seed_defaults(database)

    cats = await database.list_cats()
    assert len(cats) == 32
    assert [cat.catalog_no for cat in cats] == list(range(1, 33))
    assert all(cat.weight == 1 for cat in cats)
    assert cats[0].name == MEMCAT_32[0]["name"]
    assert cats[0].character == MEMCAT_32[0]["character"]
    assert any(phrase.kind == "main" for phrase in cats[0].phrases)
    assert cats[0].forecasts[0].body == MEMCAT_32[0]["forecast"]
    assert len(cats[0].stats) == 5
    assert await database.get_setting("deck_catalog") == DECK_CATALOG
    overview = await database.stats_overview()
    assert overview["total_rolls"] == 0

    custom_id = await database.create_cat("Свой кот", "текст", 1, None, True, 999)
    await seed_defaults(database)
    again = await database.list_cats()
    assert len(again) == 33
    assert await database.get_cat(custom_id) is not None


@pytest.mark.asyncio
async def test_template_preservation_and_new_defaults(tmp_path: Path):
    db_path = tmp_path / "templates.db"
    custom_first = "{user}, кастомный шаблон {cat}"
    await _write_legacy_db(db_path, timezone="UTC", first_roll=custom_first)
    database = reset_db_for_tests(db_path)
    await database.init()
    await seed_defaults(database)

    assert await database.get_template("first_roll") == custom_first
    assert (
        await database.get_template("repeat_roll")
        != OLD_DEFAULT_TEMPLATES["repeat_roll"]
    )
    assert await database.get_template("roll_stats_line")
    assert await database.get_setting("bot_title") == "Старый бот"


@pytest.mark.asyncio
async def test_untouched_old_templates_are_updated(tmp_path: Path):
    db_path = tmp_path / "old-templates.db"
    await _write_legacy_db(
        db_path,
        timezone="UTC",
        first_roll=OLD_DEFAULT_TEMPLATES["first_roll"],
    )
    database = reset_db_for_tests(db_path)
    await database.init()
    await seed_defaults(database)
    assert "{character}" in await database.get_template("first_roll")
    assert "{forecast}" in await database.get_template("repeat_roll")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ("GMT", "UTC"),
        ("Europe/Warsaw", "UTC"),
        ("America/New_York", "America/New_York"),
        ("UTC", "UTC"),
    ],
)
async def test_timezone_rewrite_rules(tmp_path: Path, stored: str, expected: str):
    db_path = tmp_path / f"tz-{stored.replace('/', '-')}.db"
    await _write_legacy_db(
        db_path,
        timezone=stored,
        first_roll=OLD_DEFAULT_TEMPLATES["first_roll"],
    )
    database = reset_db_for_tests(db_path)
    await database.init()
    await seed_defaults(database)
    assert await database.get_setting("timezone") == expected


@pytest.mark.asyncio
async def test_timezone_is_not_rewritten_after_catalog_is_current(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "once.db")
    await database.init()
    await seed_defaults(database)
    await database.set_setting("timezone", "GMT")
    await seed_defaults(database)
    assert await database.get_setting("timezone") == "GMT"


@pytest.mark.asyncio
async def test_create_get_and_update_cat_with_nested_fields(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "nested.db")
    await database.init()
    cat_id = await database.create_cat(
        "Тестовый кот",
        "описание",
        1,
        None,
        True,
        1,
        character="характер",
        catalog_no=99,
        phrases=[
            PhraseDraft("main", "главная", 10),
            PhraseDraft("extra", "ещё", 20),
        ],
        forecasts=[ForecastDraft("прогноз", 10)],
        stats=[StatDraft("mood", "Настроение", "😊", 10, 20, 10)],
    )
    cat = await database.get_cat(cat_id)
    assert cat is not None
    assert cat.character == "характер"
    assert cat.catalog_no == 99
    assert [phrase.body for phrase in cat.phrases] == ["главная", "ещё"]
    assert cat.forecasts[0].body == "прогноз"
    assert cat.stats[0].min_percent == 10

    await database.update_cat(
        cat_id,
        cat.name,
        cat.description,
        cat.weight,
        cat.image_path,
        True,
        cat.sort_order,
        phrases=[PhraseDraft("main", "новая", 10)],
    )
    updated = await database.get_cat(cat_id)
    assert updated is not None
    assert [phrase.body for phrase in updated.phrases] == ["новая"]
    assert updated.forecasts[0].body == "прогноз"
    listed = await database.list_cats()
    assert listed[0].stats[0].stat_key == "mood"


@pytest.mark.asyncio
async def test_roll_snapshot_and_recent_rolls_lookup(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "rolls.db")
    await database.init()
    cat_id = await database.create_cat("Кот", "описание", 1, None, True, 1)
    roll = await database.insert_roll(
        chat_id=-100,
        chat_title="Коты",
        user_id=7,
        username="ann",
        display_name="Ann",
        roll_date="2026-12-24",
        cat_id=cat_id,
        character_text="характер",
        phrase_main="главная",
        phrase_extra="ещё",
        forecast_text="прогноз",
        stats_json='[{"stat_key":"mood","percent":12}]',
    )
    assert roll.phrase_main == "главная"
    await database.save_roll_snapshot(
        roll.id,
        character_text="новый характер",
        phrase_main="новая фраза",
        phrase_extra=None,
        forecast_text="новый прогноз",
        stats_json="[]",
    )
    stored = await database.get_roll(-100, 7, "2026-12-24")
    assert stored is not None
    assert stored.character_text == "новый характер"
    recent = await database.list_recent_rolls(-100, 7)
    assert len(recent) == 1
    assert recent[0].id == roll.id
    other = await database.list_recent_rolls(-100, 8)
    assert other == []
