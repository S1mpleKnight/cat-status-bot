"""SQLite persistence for cats, daily rolls, settings, and message templates."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from app.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    character TEXT NOT NULL DEFAULT '',
    weight INTEGER NOT NULL DEFAULT 1,
    image_path TEXT,
    telegram_file_id TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cat_phrases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cat_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    FOREIGN KEY (cat_id) REFERENCES cats(id)
);

CREATE TABLE IF NOT EXISTS cat_forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cat_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    FOREIGN KEY (cat_id) REFERENCES cats(id)
);

CREATE TABLE IF NOT EXISTS cat_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cat_id INTEGER NOT NULL,
    min_percent INTEGER NOT NULL,
    max_percent INTEGER NOT NULL,
    label TEXT NOT NULL,
    emoji TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (cat_id) REFERENCES cats(id)
);

CREATE TABLE IF NOT EXISTS daily_rolls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    chat_title TEXT,
    user_id INTEGER NOT NULL,
    username TEXT,
    display_name TEXT NOT NULL,
    roll_date TEXT NOT NULL,
    cat_id INTEGER NOT NULL,
    rolled_at TEXT NOT NULL,
    character_text TEXT NOT NULL DEFAULT '',
    phrase_main TEXT NOT NULL DEFAULT '',
    phrase_extra TEXT NOT NULL DEFAULT '',
    forecast_text TEXT NOT NULL DEFAULT '',
    stats_json TEXT NOT NULL DEFAULT '[]',
    UNIQUE (chat_id, user_id, roll_date),
    FOREIGN KEY (cat_id) REFERENCES cats(id)
);

CREATE TABLE IF NOT EXISTS message_templates (
    key TEXT PRIMARY KEY,
    body TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rolls_date ON daily_rolls(roll_date);
CREATE INDEX IF NOT EXISTS idx_rolls_chat ON daily_rolls(chat_id, roll_date);
CREATE INDEX IF NOT EXISTS idx_rolls_cat ON daily_rolls(cat_id);
CREATE INDEX IF NOT EXISTS idx_rolls_user_chat
    ON daily_rolls(chat_id, user_id, roll_date);
CREATE INDEX IF NOT EXISTS idx_cat_phrases_cat ON cat_phrases(cat_id, kind);
CREATE INDEX IF NOT EXISTS idx_cat_forecasts_cat ON cat_forecasts(cat_id);
CREATE INDEX IF NOT EXISTS idx_cat_stats_cat ON cat_stats(cat_id, sort_order);
"""

CARD_TEMPLATE = "<b>{cat}</b>\n{character}\n{phrase}\n{extra}\n{forecast}\n{stats}"

OLD_DEFAULT_TEMPLATES = {
    "first_roll": ("{user}, сегодня ты — <b>{cat}</b>!\n{description}"),
    "repeat_roll": (
        "{user}, сегодня ты уже <b>{cat}</b>.\n"
        "Этот статус держится до полуночи.\n"
        "{description}"
    ),
}

DEFAULT_TEMPLATES = {
    "first_roll": CARD_TEMPLATE,
    "repeat_roll": CARD_TEMPLATE,
    "chat_board_header": "Коты чата на {date}:",
    "chat_board_line": "{user} — {cat}",
    "chat_board_empty": "Сегодня в этом чате ещё никто не вытянул кота. Напишите /cat.",
    "no_cats": "Пока нет ни одного включённого кота. Добавьте статусы в админке.",
    "stats_header": "Статистика выпадений:",
    "stats_line": "• {cat}: {count} ({percent}%)",
    "stats_empty": "Пока нет ни одного выпадения.",
    "help": (
        "Я выдаю каждому свой статус «какой ты сегодня кот» "
        "и держу его до полуночи.\n\n"
        "/cat — узнать своего кота на сегодня\n"
        "/cats — кто какой кот в этом чате\n"
        "/stats — статистика выпадений\n"
        "/help — эта справка"
    ),
}

DEFAULT_SETTINGS = {
    "timezone": "GMT",
    "bot_title": "Какой ты сегодня кот",
}


@dataclass(frozen=True)
class Cat:
    id: int
    name: str
    description: str
    character: str
    weight: int
    image_path: str | None
    telegram_file_id: str | None
    enabled: bool
    sort_order: int


@dataclass(frozen=True)
class CatPhrase:
    id: int
    cat_id: int
    kind: str
    text: str


@dataclass(frozen=True)
class CatForecast:
    id: int
    cat_id: int
    text: str


@dataclass(frozen=True)
class CatStat:
    id: int
    cat_id: int
    min_percent: int
    max_percent: int
    label: str
    emoji: str
    sort_order: int


@dataclass(frozen=True)
class DailyRoll:
    id: int
    chat_id: int
    chat_title: str | None
    user_id: int
    username: str | None
    display_name: str
    roll_date: str
    cat_id: int
    rolled_at: str
    character_text: str
    phrase_main: str
    phrase_extra: str
    forecast_text: str
    stats_json: str
    cat_name: str
    cat_description: str
    cat_image_path: str | None
    cat_telegram_file_id: str | None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _row_to_cat(row: aiosqlite.Row) -> Cat:
    return Cat(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        character=row["character"],
        weight=row["weight"],
        image_path=row["image_path"],
        telegram_file_id=row["telegram_file_id"],
        enabled=bool(row["enabled"]),
        sort_order=row["sort_order"],
    )


def _row_to_roll(row: aiosqlite.Row) -> DailyRoll:
    return DailyRoll(
        id=row["id"],
        chat_id=row["chat_id"],
        chat_title=row["chat_title"],
        user_id=row["user_id"],
        username=row["username"],
        display_name=row["display_name"],
        roll_date=row["roll_date"],
        cat_id=row["cat_id"],
        rolled_at=row["rolled_at"],
        character_text=row["character_text"] or "",
        phrase_main=row["phrase_main"] or "",
        phrase_extra=row["phrase_extra"] or "",
        forecast_text=row["forecast_text"] or "",
        stats_json=row["stats_json"] or "[]",
        cat_name=row["cat_name"],
        cat_description=row["cat_description"],
        cat_image_path=row["cat_image_path"],
        cat_telegram_file_id=row["cat_telegram_file_id"],
    )


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self.path, timeout=5)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.execute("PRAGMA busy_timeout = 5000")
        await conn.execute("PRAGMA synchronous = NORMAL")
        try:
            yield conn
        finally:
            await conn.close()

    async def init(self) -> None:
        async with self.connect() as conn:
            await conn.executescript(SCHEMA)
            await self._migrate(conn)
            for key, value in DEFAULT_SETTINGS.items():
                await conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                    (key, value),
                )
            for key, body in DEFAULT_TEMPLATES.items():
                await conn.execute(
                    "INSERT OR IGNORE INTO message_templates(key, body) VALUES (?, ?)",
                    (key, body),
                )
            await conn.commit()

    async def _migrate(self, conn: aiosqlite.Connection) -> None:
        cursor = await conn.execute("PRAGMA table_info(cats)")
        cat_columns = {row["name"] for row in await cursor.fetchall()}
        if "telegram_file_id" not in cat_columns:
            await conn.execute("ALTER TABLE cats ADD COLUMN telegram_file_id TEXT")
        if "character" not in cat_columns:
            await conn.execute(
                "ALTER TABLE cats ADD COLUMN character TEXT NOT NULL DEFAULT ''"
            )

        cursor = await conn.execute("PRAGMA table_info(daily_rolls)")
        roll_columns = {row["name"] for row in await cursor.fetchall()}
        snapshot_columns = {
            "character_text": "TEXT NOT NULL DEFAULT ''",
            "phrase_main": "TEXT NOT NULL DEFAULT ''",
            "phrase_extra": "TEXT NOT NULL DEFAULT ''",
            "forecast_text": "TEXT NOT NULL DEFAULT ''",
            "stats_json": "TEXT NOT NULL DEFAULT '[]'",
        }
        for name, definition in snapshot_columns.items():
            if name not in roll_columns:
                await conn.execute(
                    f"ALTER TABLE daily_rolls ADD COLUMN {name} {definition}"
                )

        for key, old_body in OLD_DEFAULT_TEMPLATES.items():
            await conn.execute(
                """
                UPDATE message_templates
                SET body = ?
                WHERE key = ? AND body = ?
                """,
                (DEFAULT_TEMPLATES[key], key, old_body),
            )
        await conn.execute(
            """
            UPDATE message_templates
            SET body = ?
            WHERE key = 'chat_board_line' AND body = ?
            """,
            (DEFAULT_TEMPLATES["chat_board_line"], "• {user} — {cat}"),
        )

    async def get_setting(self, key: str, default: str = "") -> str:
        async with self.connect() as conn:
            cursor = await conn.execute(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            )
            row = await cursor.fetchone()
            return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            await conn.commit()

    async def get_all_settings(self) -> dict[str, str]:
        async with self.connect() as conn:
            cursor = await conn.execute("SELECT key, value FROM settings")
            rows = await cursor.fetchall()
            return {row["key"]: row["value"] for row in rows}

    async def get_template(self, key: str) -> str:
        async with self.connect() as conn:
            cursor = await conn.execute(
                "SELECT body FROM message_templates WHERE key = ?",
                (key,),
            )
            row = await cursor.fetchone()
            if row:
                return row["body"]
            return DEFAULT_TEMPLATES.get(key, "")

    async def get_all_templates(self) -> dict[str, str]:
        async with self.connect() as conn:
            cursor = await conn.execute(
                "SELECT key, body FROM message_templates ORDER BY key"
            )
            rows = await cursor.fetchall()
            templates = dict(DEFAULT_TEMPLATES)
            templates.update({row["key"]: row["body"] for row in rows})
            return templates

    async def set_template(self, key: str, body: str) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "INSERT INTO message_templates(key, body) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET body = excluded.body",
                (key, body),
            )
            await conn.commit()

    async def list_cats(self, enabled_only: bool = False) -> list[Cat]:
        query = "SELECT * FROM cats"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY sort_order, id"
        async with self.connect() as conn:
            cursor = await conn.execute(query)
            rows = await cursor.fetchall()
            return [_row_to_cat(row) for row in rows]

    async def get_cat(self, cat_id: int) -> Cat | None:
        async with self.connect() as conn:
            cursor = await conn.execute("SELECT * FROM cats WHERE id = ?", (cat_id,))
            row = await cursor.fetchone()
            return _row_to_cat(row) if row else None

    async def count_cats(self) -> int:
        async with self.connect() as conn:
            cursor = await conn.execute("SELECT COUNT(*) AS n FROM cats")
            row = await cursor.fetchone()
            return int(row["n"])

    async def create_cat(
        self,
        name: str,
        description: str,
        weight: int,
        image_path: str | None,
        enabled: bool = True,
        sort_order: int = 0,
        character: str = "",
    ) -> int:
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cats(
                    name, description, character, weight, image_path,
                    enabled, sort_order, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    description,
                    character,
                    max(1, weight),
                    image_path,
                    1 if enabled else 0,
                    sort_order,
                    _now_iso(),
                ),
            )
            await conn.commit()
            return int(cursor.lastrowid)

    async def update_cat(
        self,
        cat_id: int,
        name: str,
        description: str,
        weight: int,
        image_path: str | None,
        enabled: bool,
        sort_order: int,
    ) -> None:
        async with self.connect() as conn:
            await conn.execute(
                """
                UPDATE cats
                SET name = ?, description = ?, weight = ?, image_path = ?,
                    telegram_file_id = CASE
                        WHEN image_path IS ? THEN telegram_file_id
                        ELSE NULL
                    END,
                    enabled = ?, sort_order = ?
                WHERE id = ?
                """,
                (
                    name,
                    description,
                    max(1, weight),
                    image_path,
                    image_path,
                    1 if enabled else 0,
                    sort_order,
                    cat_id,
                ),
            )
            await conn.commit()

    async def set_cat_telegram_file_id(
        self, cat_id: int, telegram_file_id: str | None
    ) -> None:
        """Store or clear the Telegram file_id reused for later photo sends."""
        async with self.connect() as conn:
            await conn.execute(
                "UPDATE cats SET telegram_file_id = ? WHERE id = ?",
                (telegram_file_id, cat_id),
            )
            await conn.commit()

    async def delete_cat(self, cat_id: int) -> None:
        async with self.connect() as conn:
            await conn.execute("DELETE FROM daily_rolls WHERE cat_id = ?", (cat_id,))
            await conn.execute("DELETE FROM cat_phrases WHERE cat_id = ?", (cat_id,))
            await conn.execute("DELETE FROM cat_forecasts WHERE cat_id = ?", (cat_id,))
            await conn.execute("DELETE FROM cat_stats WHERE cat_id = ?", (cat_id,))
            await conn.execute("DELETE FROM cats WHERE id = ?", (cat_id,))
            await conn.commit()

    async def add_cat_phrase(self, cat_id: int, kind: str, text: str) -> int:
        """Store a main or extra phrase for a cat."""
        if kind not in {"main", "extra"}:
            raise ValueError("phrase kind must be main or extra")
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cat_phrases(cat_id, kind, text)
                VALUES (?, ?, ?)
                """,
                (cat_id, kind, text),
            )
            await conn.commit()
            return int(cursor.lastrowid)

    async def list_cat_phrases(
        self, cat_id: int, kind: str | None = None
    ) -> list[CatPhrase]:
        """Return stored phrases for a cat, optionally filtered by kind."""
        query = "SELECT * FROM cat_phrases WHERE cat_id = ?"
        params: list[Any] = [cat_id]
        if kind is not None:
            query += " AND kind = ?"
            params.append(kind)
        query += " ORDER BY id"
        async with self.connect() as conn:
            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
            return [
                CatPhrase(
                    id=row["id"],
                    cat_id=row["cat_id"],
                    kind=row["kind"],
                    text=row["text"],
                )
                for row in rows
            ]

    async def add_cat_forecast(self, cat_id: int, text: str) -> int:
        """Store a forecast line for a cat."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                "INSERT INTO cat_forecasts(cat_id, text) VALUES (?, ?)",
                (cat_id, text),
            )
            await conn.commit()
            return int(cursor.lastrowid)

    async def list_cat_forecasts(self, cat_id: int) -> list[CatForecast]:
        """Return stored forecasts for a cat."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM cat_forecasts WHERE cat_id = ? ORDER BY id",
                (cat_id,),
            )
            rows = await cursor.fetchall()
            return [
                CatForecast(id=row["id"], cat_id=row["cat_id"], text=row["text"])
                for row in rows
            ]

    async def add_cat_stat(
        self,
        cat_id: int,
        min_percent: int,
        max_percent: int,
        label: str,
        emoji: str,
        sort_order: int = 0,
    ) -> int:
        """Store one named stat range for a cat."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cat_stats(
                    cat_id, min_percent, max_percent, label, emoji, sort_order
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cat_id, min_percent, max_percent, label, emoji, sort_order),
            )
            await conn.commit()
            return int(cursor.lastrowid)

    async def list_cat_stats(self, cat_id: int) -> list[CatStat]:
        """Return stored stats for a cat in display order."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM cat_stats
                WHERE cat_id = ?
                ORDER BY sort_order, id
                """,
                (cat_id,),
            )
            rows = await cursor.fetchall()
            return [
                CatStat(
                    id=row["id"],
                    cat_id=row["cat_id"],
                    min_percent=int(row["min_percent"]),
                    max_percent=int(row["max_percent"]),
                    label=row["label"],
                    emoji=row["emoji"],
                    sort_order=int(row["sort_order"]),
                )
                for row in rows
            ]

    async def list_recent_cat_ids(
        self,
        chat_id: int,
        user_id: int,
        start_date: str,
        end_date: str,
    ) -> set[int]:
        """Return cat ids rolled by this user in this chat in [start, end)."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT DISTINCT cat_id
                FROM daily_rolls
                WHERE chat_id = ? AND user_id = ?
                  AND roll_date >= ? AND roll_date < ?
                """,
                (chat_id, user_id, start_date, end_date),
            )
            rows = await cursor.fetchall()
            return {int(row["cat_id"]) for row in rows}

    async def get_roll(
        self, chat_id: int, user_id: int, roll_date: str
    ) -> DailyRoll | None:
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT r.*, c.name AS cat_name, c.description AS cat_description,
                       c.image_path AS cat_image_path,
                       c.telegram_file_id AS cat_telegram_file_id
                FROM daily_rolls r
                JOIN cats c ON c.id = r.cat_id
                WHERE r.chat_id = ? AND r.user_id = ? AND r.roll_date = ?
                """,
                (chat_id, user_id, roll_date),
            )
            row = await cursor.fetchone()
            return _row_to_roll(row) if row else None

    async def insert_roll(
        self,
        chat_id: int,
        chat_title: str | None,
        user_id: int,
        username: str | None,
        display_name: str,
        roll_date: str,
        cat_id: int,
        character_text: str = "",
        phrase_main: str = "",
        phrase_extra: str = "",
        forecast_text: str = "",
        stats_json: str = "[]",
    ) -> DailyRoll:
        async with self.connect() as conn:
            await conn.execute(
                """
                INSERT INTO daily_rolls(
                    chat_id, chat_title, user_id, username, display_name,
                    roll_date, cat_id, rolled_at, character_text, phrase_main,
                    phrase_extra, forecast_text, stats_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chat_id,
                    chat_title,
                    user_id,
                    username,
                    display_name,
                    roll_date,
                    cat_id,
                    _now_iso(),
                    character_text,
                    phrase_main,
                    phrase_extra,
                    forecast_text,
                    stats_json,
                ),
            )
            await conn.commit()
        roll = await self.get_roll(chat_id, user_id, roll_date)
        if roll is None:
            raise RuntimeError("Не удалось сохранить выпадение")
        return roll

    async def list_chat_rolls(self, chat_id: int, roll_date: str) -> list[DailyRoll]:
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT r.*, c.name AS cat_name, c.description AS cat_description,
                       c.image_path AS cat_image_path,
                       c.telegram_file_id AS cat_telegram_file_id
                FROM daily_rolls r
                JOIN cats c ON c.id = r.cat_id
                WHERE r.chat_id = ? AND r.roll_date = ?
                ORDER BY r.rolled_at
                """,
                (chat_id, roll_date),
            )
            rows = await cursor.fetchall()
            return [_row_to_roll(row) for row in rows]

    async def stats_by_cat(
        self,
        chat_id: int | None = None,
        roll_date: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if chat_id is not None:
            clauses.append("r.chat_id = ?")
            params.append(chat_id)
        if roll_date is not None:
            clauses.append("r.roll_date = ?")
            params.append(roll_date)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT c.id AS cat_id, c.name AS cat_name, COUNT(*) AS count
            FROM daily_rolls r
            JOIN cats c ON c.id = r.cat_id
            {where}
            GROUP BY c.id, c.name
            ORDER BY count DESC, c.name
        """
        async with self.connect() as conn:
            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
            return [
                {
                    "cat_id": row["cat_id"],
                    "cat_name": row["cat_name"],
                    "count": row["count"],
                }
                for row in rows
            ]

    async def stats_overview(self) -> dict[str, Any]:
        async with self.connect() as conn:
            total = await (
                await conn.execute("SELECT COUNT(*) AS n FROM daily_rolls")
            ).fetchone()
            users = await (
                await conn.execute(
                    "SELECT COUNT(DISTINCT user_id) AS n FROM daily_rolls"
                )
            ).fetchone()
            chats = await (
                await conn.execute(
                    "SELECT COUNT(DISTINCT chat_id) AS n FROM daily_rolls"
                )
            ).fetchone()
            days = await (
                await conn.execute(
                    "SELECT COUNT(DISTINCT roll_date) AS n FROM daily_rolls"
                )
            ).fetchone()
            recent_cursor = await conn.execute(
                """
                SELECT r.roll_date, r.display_name, r.chat_title, c.name AS cat_name
                FROM daily_rolls r
                JOIN cats c ON c.id = r.cat_id
                ORDER BY r.rolled_at DESC
                LIMIT 20
                """
            )
            recent = [dict(row) for row in await recent_cursor.fetchall()]
            chats_cursor = await conn.execute(
                """
                SELECT chat_id, COALESCE(chat_title, CAST(chat_id AS TEXT)) AS title,
                       COUNT(*) AS rolls
                FROM daily_rolls
                GROUP BY chat_id
                ORDER BY rolls DESC
                """
            )
            chat_rows = [dict(row) for row in await chats_cursor.fetchall()]
            return {
                "total_rolls": int(total["n"]),
                "unique_users": int(users["n"]),
                "unique_chats": int(chats["n"]),
                "days": int(days["n"]),
                "recent": recent,
                "chats": chat_rows,
            }

    async def export_snapshot(self) -> str:
        payload = {
            "settings": await self.get_all_settings(),
            "templates": await self.get_all_templates(),
            "cats": [cat.__dict__ for cat in await self.list_cats()],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)


_db: Database | None = None


def get_db() -> Database:
    global _db
    if _db is None:
        _db = Database(get_settings().database_path)
    return _db


def reset_db_for_tests(path: Path) -> Database:
    global _db
    _db = Database(path)
    return _db
