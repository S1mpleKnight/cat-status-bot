"""Tests for SQLite durability settings."""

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
