"""Rate limiting for admin login attempts (persisted in SQLite)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.db import Database

LOGIN_FAILURE_THRESHOLD = 5
BASE_LOCK_SECONDS = 60
MAX_LOCK_SECONDS = 3600


@dataclass(frozen=True)
class LoginLimitStatus:
    allowed: bool
    retry_after_seconds: int | None = None


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _lock_duration_seconds(failure_count: int) -> int:
    excess = max(0, failure_count - LOGIN_FAILURE_THRESHOLD)
    seconds = BASE_LOCK_SECONDS * (2**excess)
    return min(seconds, MAX_LOCK_SECONDS)


async def check_login_allowed(db: Database, client_ip: str) -> LoginLimitStatus:
    failure_count, locked_until = await db.get_login_attempt(client_ip)
    if locked_until:
        until = _parse_iso(locked_until)
        now = datetime.now(UTC)
        if until > now:
            retry = int((until - now).total_seconds())
            return LoginLimitStatus(allowed=False, retry_after_seconds=max(1, retry))
        await db.upsert_login_attempt(client_ip, failure_count, None)
    return LoginLimitStatus(allowed=True)


async def record_failed_login(db: Database, client_ip: str) -> LoginLimitStatus:
    failure_count, _locked_until = await db.get_login_attempt(client_ip)
    failure_count += 1
    lock_until: str | None = None
    retry_after: int | None = None
    if failure_count >= LOGIN_FAILURE_THRESHOLD:
        seconds = _lock_duration_seconds(failure_count)
        until = datetime.now(UTC) + timedelta(seconds=seconds)
        lock_until = until.isoformat()
        retry_after = seconds
    await db.upsert_login_attempt(client_ip, failure_count, lock_until)
    if lock_until:
        return LoginLimitStatus(allowed=False, retry_after_seconds=retry_after)
    return LoginLimitStatus(allowed=True)


async def reset_login_attempts(db: Database, client_ip: str) -> None:
    await db.clear_login_attempt(client_ip)
