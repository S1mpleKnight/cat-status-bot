"""SQLite persistence for cats, daily rolls, settings, and message templates."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from app.catalog import DECK_CATALOG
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
    catalog_no INTEGER,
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
    kind TEXT NOT NULL CHECK (kind IN ('main', 'extra')),
    body TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (cat_id) REFERENCES cats(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cat_forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cat_id INTEGER NOT NULL,
    body TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (cat_id) REFERENCES cats(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cat_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cat_id INTEGER NOT NULL,
    stat_key TEXT NOT NULL,
    label TEXT NOT NULL,
    emoji TEXT NOT NULL DEFAULT '',
    min_percent INTEGER NOT NULL,
    max_percent INTEGER NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (cat_id) REFERENCES cats(id) ON DELETE CASCADE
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
    character_text TEXT,
    phrase_main TEXT,
    phrase_extra TEXT,
    forecast_text TEXT,
    stats_json TEXT,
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
CREATE INDEX IF NOT EXISTS idx_rolls_user ON daily_rolls(chat_id, user_id, rolled_at);
CREATE INDEX IF NOT EXISTS idx_phrases_cat ON cat_phrases(cat_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_forecasts_cat ON cat_forecasts(cat_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_stats_cat ON cat_stats(cat_id, sort_order);

CREATE TABLE IF NOT EXISTS login_attempts (
    client_ip TEXT PRIMARY KEY,
    failure_count INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);
"""

OLD_DEFAULT_TEMPLATES = {
    "first_roll": ("{user}, сегодня ты — <b>{cat}</b>!\n{description}"),
    "repeat_roll": (
        "{user}, сегодня ты уже <b>{cat}</b>.\n"
        "Этот статус держится до полуночи.\n"
        "{description}"
    ),
    "chat_board_header": "Коты чата на {date}:",
    "chat_board_line": "• {user} — {cat}",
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

DEFAULT_TEMPLATES = {
    "first_roll": (
        "{user}, сегодня ты — <b>{cat}</b>!\n"
        "{character}\n\n"
        "{phrase}\n\n"
        "{extra}\n\n"
        "🔮 {forecast}\n\n"
        "{stats}"
    ),
    "repeat_roll": (
        "{user}, сегодня ты уже <b>{cat}</b>.\n"
        "Этот статус держится до полуночи.\n"
        "{character}\n\n"
        "{phrase}\n\n"
        "{extra}\n\n"
        "🔮 {forecast}\n\n"
        "{stats}"
    ),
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
    "roll_stats_line": "{emoji} {label}: {percent}%",
    "roll_forecast": "🔮 {forecast}",
}

DEFAULT_SETTINGS = {
    "timezone": "UTC",
    "bot_title": "Какой ты сегодня кот",
}

REWRITE_TIMEZONES = {"GMT", "Europe/Warsaw"}


@dataclass(frozen=True)
class CatPhrase:
    """One stored phrase for a cat."""

    id: int
    cat_id: int
    kind: str
    body: str
    sort_order: int


@dataclass(frozen=True)
class CatForecast:
    """One stored forecast for a cat."""

    id: int
    cat_id: int
    body: str
    sort_order: int


STAT_MOOD = "mood"
STAT_LUCK = "luck"
STAT_SANITY = "sanity"
STAT_CUSTOM_1 = "custom_1"
STAT_CUSTOM_2 = "custom_2"
BUILTIN_STATS = (
    (STAT_MOOD, "😊", "Настроение", 10),
    (STAT_LUCK, "🍀", "Удача", 20),
    (STAT_SANITY, "🧠", "Адекватность", 30),
)


@dataclass(frozen=True)
class CatStat:
    """One stored stat range for a cat."""

    id: int
    cat_id: int
    stat_key: str
    label: str
    emoji: str
    min_percent: int
    max_percent: int
    sort_order: int


@dataclass(frozen=True)
class CardStat:
    """Stat range submitted by the admin card form."""

    stat_key: str
    label: str
    emoji: str
    min_percent: int
    max_percent: int
    sort_order: int


@dataclass(frozen=True)
class CatCard:
    """A cat together with the phrases, forecast, and stats shown in admin."""

    cat: Cat
    main_phrase: str
    extra_phrases: tuple[str, ...]
    forecast: str
    stats: tuple[CatStat, ...]


@dataclass(frozen=True)
class PhraseDraft:
    """Phrase payload used when creating or updating a cat."""

    kind: str
    body: str
    sort_order: int = 0


@dataclass(frozen=True)
class ForecastDraft:
    """Forecast payload used when creating or updating a cat."""

    body: str
    sort_order: int = 0


@dataclass(frozen=True)
class StatDraft:
    """Stat payload used when creating or updating a cat."""

    stat_key: str
    label: str
    emoji: str
    min_percent: int
    max_percent: int
    sort_order: int = 0


@dataclass(frozen=True)
class Cat:
    """A cat status with optional nested catalog fields."""

    id: int
    name: str
    description: str
    weight: int
    image_path: str | None
    telegram_file_id: str | None
    enabled: bool
    sort_order: int
    character: str = ""
    catalog_no: int | None = None
    phrases: tuple[CatPhrase, ...] = field(default_factory=tuple)
    forecasts: tuple[CatForecast, ...] = field(default_factory=tuple)
    stats: tuple[CatStat, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class DailyRoll:
    """A stored daily roll, including the card snapshot when present."""

    id: int
    chat_id: int
    chat_title: str | None
    user_id: int
    username: str | None
    display_name: str
    roll_date: str
    cat_id: int
    rolled_at: str
    cat_name: str
    cat_description: str
    cat_image_path: str | None
    cat_telegram_file_id: str | None
    character_text: str | None = None
    phrase_main: str | None = None
    phrase_extra: str | None = None
    forecast_text: str | None = None
    stats_json: str | None = None
    cat_character: str = ""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _row_to_cat(
    row: aiosqlite.Row,
    phrases: Sequence[CatPhrase] = (),
    forecasts: Sequence[CatForecast] = (),
    stats: Sequence[CatStat] = (),
) -> Cat:
    return Cat(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        weight=row["weight"],
        image_path=row["image_path"],
        telegram_file_id=row["telegram_file_id"],
        enabled=bool(row["enabled"]),
        sort_order=row["sort_order"],
        character=row["character"] or "",
        catalog_no=row["catalog_no"],
        phrases=tuple(phrases),
        forecasts=tuple(forecasts),
        stats=tuple(stats),
    )


def _row_to_phrase(row: aiosqlite.Row) -> CatPhrase:
    return CatPhrase(
        id=row["id"],
        cat_id=row["cat_id"],
        kind=row["kind"],
        body=row["body"],
        sort_order=row["sort_order"],
    )


def _row_to_forecast(row: aiosqlite.Row) -> CatForecast:
    return CatForecast(
        id=row["id"],
        cat_id=row["cat_id"],
        body=row["body"],
        sort_order=row["sort_order"],
    )


def _row_to_stat(row: aiosqlite.Row) -> CatStat:
    return CatStat(
        id=row["id"],
        cat_id=row["cat_id"],
        stat_key=row["stat_key"],
        label=row["label"],
        emoji=row["emoji"],
        min_percent=row["min_percent"],
        max_percent=row["max_percent"],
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
        cat_name=row["cat_name"],
        cat_description=row["cat_description"],
        cat_image_path=row["cat_image_path"],
        cat_telegram_file_id=row["cat_telegram_file_id"],
        character_text=row["character_text"],
        phrase_main=row["phrase_main"],
        phrase_extra=row["phrase_extra"],
        forecast_text=row["forecast_text"],
        stats_json=row["stats_json"],
        cat_character=row["cat_character"] or "",
    )


class Database:
    """Async SQLite access for cats, rolls, settings, and templates."""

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
        cat_columns = await self._table_columns(conn, "cats")
        if "telegram_file_id" not in cat_columns:
            await conn.execute("ALTER TABLE cats ADD COLUMN telegram_file_id TEXT")
        if "character" not in cat_columns:
            await conn.execute(
                "ALTER TABLE cats ADD COLUMN character TEXT NOT NULL DEFAULT ''"
            )
        if "catalog_no" not in cat_columns:
            await conn.execute("ALTER TABLE cats ADD COLUMN catalog_no INTEGER")

        roll_columns = await self._table_columns(conn, "daily_rolls")
        for column in (
            "character_text",
            "phrase_main",
            "phrase_extra",
            "forecast_text",
            "stats_json",
        ):
            if column not in roll_columns:
                await conn.execute(f"ALTER TABLE daily_rolls ADD COLUMN {column} TEXT")

    async def _table_columns(self, conn: aiosqlite.Connection, table: str) -> set[str]:
        cursor = await conn.execute(f"PRAGMA table_info({table})")
        return {row["name"] for row in await cursor.fetchall()}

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

    async def apply_catalog_settings_migration(self) -> None:
        """Rewrite default timezone and untouched templates for the new deck."""
        timezone = await self.get_setting("timezone", "UTC")
        if timezone in REWRITE_TIMEZONES:
            await self.set_setting("timezone", "UTC")

        templates = await self.get_all_templates()
        for key, old_body in OLD_DEFAULT_TEMPLATES.items():
            stored = templates.get(key)
            if stored == old_body:
                await self.set_template(key, DEFAULT_TEMPLATES[key])
        for key, body in DEFAULT_TEMPLATES.items():
            current = await self.get_template(key)
            if not current:
                await self.set_template(key, body)

    async def list_cats(self, enabled_only: bool = False) -> list[Cat]:
        query = "SELECT * FROM cats"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY sort_order, id"
        async with self.connect() as conn:
            cursor = await conn.execute(query)
            rows = await cursor.fetchall()
            return [await self._cat_from_row(conn, row) for row in rows]

    async def get_cat(self, cat_id: int) -> Cat | None:
        async with self.connect() as conn:
            cursor = await conn.execute("SELECT * FROM cats WHERE id = ?", (cat_id,))
            row = await cursor.fetchone()
            if row is None:
                return None
            return await self._cat_from_row(conn, row)

    async def get_cat_card(self, cat_id: int) -> CatCard | None:
        """Load a cat together with phrases, forecast, and percent ranges."""
        cat = await self.get_cat(cat_id)
        if cat is None:
            return None
        main_phrase = ""
        extra_phrases: list[str] = []
        for phrase in cat.phrases:
            if phrase.kind == "main" and not main_phrase:
                main_phrase = phrase.body
            elif phrase.kind == "extra":
                extra_phrases.append(phrase.body)
        forecast = cat.forecasts[0].body if cat.forecasts else ""
        return CatCard(
            cat=cat,
            main_phrase=main_phrase,
            extra_phrases=tuple(extra_phrases),
            forecast=forecast,
            stats=cat.stats,
        )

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
        catalog_no: int | None = None,
        phrases: Sequence[PhraseDraft] | None = None,
        forecasts: Sequence[ForecastDraft] | None = None,
        stats: Sequence[StatDraft] | None = None,
    ) -> int:
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cats(
                    name, description, character, catalog_no, weight, image_path,
                    enabled, sort_order, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    description,
                    character,
                    catalog_no,
                    max(1, weight),
                    image_path,
                    1 if enabled else 0,
                    sort_order,
                    _now_iso(),
                ),
            )
            cat_id = int(cursor.lastrowid)
            await self._replace_nested(
                conn,
                cat_id,
                phrases=phrases or (),
                forecasts=forecasts or (),
                stats=stats or (),
            )
            await conn.commit()
            return cat_id

    async def update_cat(
        self,
        cat_id: int,
        name: str,
        description: str,
        weight: int,
        image_path: str | None,
        enabled: bool,
        sort_order: int,
        character: str | None = None,
        catalog_no: int | None = None,
        phrases: Sequence[PhraseDraft] | None = None,
        forecasts: Sequence[ForecastDraft] | None = None,
        stats: Sequence[StatDraft] | None = None,
    ) -> None:
        async with self.connect() as conn:
            current = await conn.execute(
                "SELECT character, catalog_no FROM cats WHERE id = ?",
                (cat_id,),
            )
            row = await current.fetchone()
            next_character = (
                character
                if character is not None
                else (row["character"] if row else "")
            )
            next_catalog_no = (
                catalog_no
                if catalog_no is not None
                else (row["catalog_no"] if row else None)
            )
            await conn.execute(
                """
                UPDATE cats
                SET name = ?, description = ?, character = ?, catalog_no = ?,
                    weight = ?, image_path = ?,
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
                    next_character,
                    next_catalog_no,
                    max(1, weight),
                    image_path,
                    image_path,
                    1 if enabled else 0,
                    sort_order,
                    cat_id,
                ),
            )
            if phrases is not None or forecasts is not None or stats is not None:
                existing = await self._load_nested(conn, cat_id)
                await self._replace_nested(
                    conn,
                    cat_id,
                    phrases=phrases if phrases is not None else existing[0],
                    forecasts=forecasts if forecasts is not None else existing[1],
                    stats=stats if stats is not None else existing[2],
                )
            await conn.commit()

    async def save_cat_card(
        self,
        *,
        cat_id: int | None,
        name: str,
        character: str,
        main_phrase: str,
        extra_phrases: list[str],
        forecast: str,
        stats: Sequence[CardStat],
        weight: int,
        image_path: str | None,
        enabled: bool,
        sort_order: int,
    ) -> int:
        """Create or replace a cat card, including phrases, forecast, and stats."""
        phrases = [
            PhraseDraft(kind="main", body=main_phrase, sort_order=10),
            *[
                PhraseDraft(kind="extra", body=phrase, sort_order=(index + 2) * 10)
                for index, phrase in enumerate(extra_phrases)
            ],
        ]
        forecasts = [ForecastDraft(body=forecast, sort_order=10)]
        stat_drafts = [
            StatDraft(
                stat_key=stat.stat_key,
                label=stat.label,
                emoji=stat.emoji,
                min_percent=stat.min_percent,
                max_percent=stat.max_percent,
                sort_order=stat.sort_order,
            )
            for stat in stats
        ]
        if cat_id is None:
            return await self.create_cat(
                name=name,
                description=character,
                weight=weight,
                image_path=image_path,
                enabled=enabled,
                sort_order=sort_order,
                character=character,
                phrases=phrases,
                forecasts=forecasts,
                stats=stat_drafts,
            )
        existing = await self.get_cat(cat_id)
        description = existing.description if existing is not None else character
        await self.update_cat(
            cat_id=cat_id,
            name=name,
            description=description,
            weight=weight,
            image_path=image_path,
            enabled=enabled,
            sort_order=sort_order,
            character=character,
            phrases=phrases,
            forecasts=forecasts,
            stats=stat_drafts,
        )
        return cat_id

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

    async def delete_all_cats_and_rolls(self) -> None:
        """Remove every cat, nested catalog row, and daily roll."""
        async with self.connect() as conn:
            await conn.execute("DELETE FROM daily_rolls")
            await conn.execute("DELETE FROM cat_phrases")
            await conn.execute("DELETE FROM cat_forecasts")
            await conn.execute("DELETE FROM cat_stats")
            await conn.execute("DELETE FROM cats")
            await conn.commit()

    async def add_cat_phrase(self, cat_id: int, kind: str, body: str) -> int:
        """Store a main or extra phrase for a cat."""
        if kind not in {"main", "extra"}:
            raise ValueError("phrase kind must be main or extra")
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cat_phrases(cat_id, kind, body, sort_order)
                VALUES (?, ?, ?, ?)
                """,
                (cat_id, kind, body, 0),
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
        query += " ORDER BY sort_order, id"
        async with self.connect() as conn:
            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
            return [_row_to_phrase(row) for row in rows]

    async def add_cat_forecast(self, cat_id: int, body: str) -> int:
        """Store a forecast line for a cat."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cat_forecasts(cat_id, body, sort_order)
                VALUES (?, ?, ?)
                """,
                (cat_id, body, 0),
            )
            await conn.commit()
            return int(cursor.lastrowid)

    async def list_cat_forecasts(self, cat_id: int) -> list[CatForecast]:
        """Return stored forecasts for a cat."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM cat_forecasts
                WHERE cat_id = ?
                ORDER BY sort_order, id
                """,
                (cat_id,),
            )
            rows = await cursor.fetchall()
            return [_row_to_forecast(row) for row in rows]

    async def add_cat_stat(
        self,
        cat_id: int,
        min_percent: int,
        max_percent: int,
        label: str,
        emoji: str,
        sort_order: int = 0,
        stat_key: str = "",
    ) -> int:
        """Store one named stat range for a cat."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO cat_stats(
                    cat_id, stat_key, label, emoji, min_percent, max_percent,
                    sort_order
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cat_id,
                    stat_key or label,
                    label,
                    emoji,
                    min_percent,
                    max_percent,
                    sort_order,
                ),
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
            return [_row_to_stat(row) for row in rows]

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
                       c.character AS cat_character,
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
        character_text: str | None = None,
        phrase_main: str | None = None,
        phrase_extra: str | None = None,
        forecast_text: str | None = None,
        stats_json: str | None = None,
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

    async def save_roll_snapshot(
        self,
        roll_id: int,
        *,
        character_text: str | None,
        phrase_main: str | None,
        phrase_extra: str | None,
        forecast_text: str | None,
        stats_json: str | None,
    ) -> None:
        """Store the card snapshot that was shown for this roll."""
        async with self.connect() as conn:
            await conn.execute(
                """
                UPDATE daily_rolls
                SET character_text = ?, phrase_main = ?, phrase_extra = ?,
                    forecast_text = ?, stats_json = ?
                WHERE id = ?
                """,
                (
                    character_text,
                    phrase_main,
                    phrase_extra,
                    forecast_text,
                    stats_json,
                    roll_id,
                ),
            )
            await conn.commit()

    async def list_recent_rolls(
        self,
        chat_id: int,
        user_id: int,
        limit: int = 20,
    ) -> list[DailyRoll]:
        """Return recent rolls for cooldown lookup by chat and user."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT r.*, c.name AS cat_name, c.description AS cat_description,
                       c.character AS cat_character,
                       c.image_path AS cat_image_path,
                       c.telegram_file_id AS cat_telegram_file_id
                FROM daily_rolls r
                JOIN cats c ON c.id = r.cat_id
                WHERE r.chat_id = ? AND r.user_id = ?
                ORDER BY r.rolled_at DESC, r.id DESC
                LIMIT ?
                """,
                (chat_id, user_id, max(1, limit)),
            )
            rows = await cursor.fetchall()
            return [_row_to_roll(row) for row in rows]

    async def list_chat_rolls(self, chat_id: int, roll_date: str) -> list[DailyRoll]:
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT r.*, c.name AS cat_name, c.description AS cat_description,
                       c.character AS cat_character,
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

    async def get_login_attempt(self, client_ip: str) -> tuple[int, str | None]:
        """Return the failure count and lock expiry for a login client."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT failure_count, locked_until
                FROM login_attempts WHERE client_ip = ?
                """,
                (client_ip,),
            )
            row = await cursor.fetchone()
            if row is None:
                return 0, None
            locked = row["locked_until"]
            return int(row["failure_count"]), locked if locked else None

    async def upsert_login_attempt(
        self,
        client_ip: str,
        failure_count: int,
        locked_until: str | None,
    ) -> None:
        """Store the latest login failure count and optional lock expiry."""
        async with self.connect() as conn:
            await conn.execute(
                """
                INSERT INTO login_attempts(client_ip, failure_count, locked_until)
                VALUES (?, ?, ?)
                ON CONFLICT(client_ip) DO UPDATE SET
                    failure_count = excluded.failure_count,
                    locked_until = excluded.locked_until
                """,
                (client_ip, failure_count, locked_until),
            )
            await conn.commit()

    async def clear_login_attempt(self, client_ip: str) -> None:
        """Delete stored login failures for a client after a successful login."""
        async with self.connect() as conn:
            await conn.execute(
                "DELETE FROM login_attempts WHERE client_ip = ?",
                (client_ip,),
            )
            await conn.commit()

    async def export_snapshot(self) -> str:
        payload = {
            "settings": await self.get_all_settings(),
            "templates": await self.get_all_templates(),
            "cats": [self._cat_export(cat) for cat in await self.list_cats()],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    async def catalog_is_current(self) -> bool:
        return await self.get_setting("deck_catalog") == DECK_CATALOG

    async def _cat_from_row(
        self, conn: aiosqlite.Connection, row: aiosqlite.Row
    ) -> Cat:
        phrases, forecasts, stats = await self._load_nested(conn, int(row["id"]))
        return _row_to_cat(row, phrases, forecasts, stats)

    async def _load_nested(
        self, conn: aiosqlite.Connection, cat_id: int
    ) -> tuple[list[CatPhrase], list[CatForecast], list[CatStat]]:
        phrase_cursor = await conn.execute(
            """
            SELECT * FROM cat_phrases
            WHERE cat_id = ?
            ORDER BY sort_order, id
            """,
            (cat_id,),
        )
        forecast_cursor = await conn.execute(
            """
            SELECT * FROM cat_forecasts
            WHERE cat_id = ?
            ORDER BY sort_order, id
            """,
            (cat_id,),
        )
        stat_cursor = await conn.execute(
            """
            SELECT * FROM cat_stats
            WHERE cat_id = ?
            ORDER BY sort_order, id
            """,
            (cat_id,),
        )
        phrases = [_row_to_phrase(item) for item in await phrase_cursor.fetchall()]
        forecasts = [
            _row_to_forecast(item) for item in await forecast_cursor.fetchall()
        ]
        stats = [_row_to_stat(item) for item in await stat_cursor.fetchall()]
        return phrases, forecasts, stats

    async def _replace_nested(
        self,
        conn: aiosqlite.Connection,
        cat_id: int,
        phrases: Sequence[PhraseDraft | CatPhrase],
        forecasts: Sequence[ForecastDraft | CatForecast],
        stats: Sequence[StatDraft | CatStat],
    ) -> None:
        await conn.execute("DELETE FROM cat_phrases WHERE cat_id = ?", (cat_id,))
        await conn.execute("DELETE FROM cat_forecasts WHERE cat_id = ?", (cat_id,))
        await conn.execute("DELETE FROM cat_stats WHERE cat_id = ?", (cat_id,))
        for index, phrase in enumerate(phrases):
            await conn.execute(
                """
                INSERT INTO cat_phrases(cat_id, kind, body, sort_order)
                VALUES (?, ?, ?, ?)
                """,
                (
                    cat_id,
                    phrase.kind,
                    phrase.body,
                    phrase.sort_order or (index + 1) * 10,
                ),
            )
        for index, forecast in enumerate(forecasts):
            await conn.execute(
                """
                INSERT INTO cat_forecasts(cat_id, body, sort_order)
                VALUES (?, ?, ?)
                """,
                (cat_id, forecast.body, forecast.sort_order or (index + 1) * 10),
            )
        for index, stat in enumerate(stats):
            await conn.execute(
                """
                INSERT INTO cat_stats(
                    cat_id, stat_key, label, emoji, min_percent, max_percent,
                    sort_order
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cat_id,
                    stat.stat_key,
                    stat.label,
                    stat.emoji,
                    stat.min_percent,
                    stat.max_percent,
                    stat.sort_order or (index + 1) * 10,
                ),
            )

    def _cat_export(self, cat: Cat) -> dict[str, Any]:
        payload = {
            "id": cat.id,
            "name": cat.name,
            "description": cat.description,
            "character": cat.character,
            "catalog_no": cat.catalog_no,
            "weight": cat.weight,
            "image_path": cat.image_path,
            "telegram_file_id": cat.telegram_file_id,
            "enabled": cat.enabled,
            "sort_order": cat.sort_order,
            "phrases": [phrase.__dict__ for phrase in cat.phrases],
            "forecasts": [forecast.__dict__ for forecast in cat.forecasts],
            "stats": [stat.__dict__ for stat in cat.stats],
        }
        return payload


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
