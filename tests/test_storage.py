"""Tests for SQLite durability settings and Telegram file_id reuse."""

from pathlib import Path

import pytest
from app.db import reset_db_for_tests


@pytest.mark.asyncio
async def test_connection_enables_wal_and_busy_timeout(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "wal.db")
    await database.init()
    async with database.connect() as conn:
        journal = await (await conn.execute("PRAGMA journal_mode")).fetchone()
        timeout = await (await conn.execute("PRAGMA busy_timeout")).fetchone()
        foreign_keys = await (await conn.execute("PRAGMA foreign_keys")).fetchone()
    assert str(journal[0]).lower() == "wal"
    assert int(timeout[0]) == 5000
    assert int(foreign_keys[0]) == 1


@pytest.mark.asyncio
async def test_replacing_image_clears_telegram_file_id(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "fileid.db")
    await database.init()
    cat_id = await database.create_cat("Сонный кот", "спит", 1, "old.png", True, 1)
    await database.set_cat_telegram_file_id(cat_id, "telegram-file")
    cat = await database.get_cat(cat_id)
    assert cat is not None
    assert cat.telegram_file_id == "telegram-file"

    await database.update_cat(
        cat_id,
        cat.name,
        cat.description,
        cat.weight,
        "new.png",
        True,
        cat.sort_order,
    )
    updated = await database.get_cat(cat_id)
    assert updated is not None
    assert updated.image_path == "new.png"
    assert updated.telegram_file_id is None


@pytest.mark.asyncio
async def test_keeping_image_preserves_telegram_file_id(tmp_path: Path):
    database = reset_db_for_tests(tmp_path / "keep.db")
    await database.init()
    cat_id = await database.create_cat("Сонный кот", "спит", 1, "same.png", True, 1)
    await database.set_cat_telegram_file_id(cat_id, "telegram-file")
    cat = await database.get_cat(cat_id)
    assert cat is not None
    await database.update_cat(
        cat_id,
        "Новое имя",
        cat.description,
        cat.weight,
        cat.image_path,
        True,
        cat.sort_order,
    )
    updated = await database.get_cat(cat_id)
    assert updated is not None
    assert updated.name == "Новое имя"
    assert updated.telegram_file_id == "telegram-file"
