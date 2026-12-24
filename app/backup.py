"""Create a consistent snapshot of the SQLite database and uploaded images."""

from __future__ import annotations

import asyncio
import logging
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)


async def create_backup(destination: Path | None = None) -> Path:
    """Write a timestamped backup of the database and uploads."""
    settings = get_settings()
    backup_root = destination or settings.backup_dir
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    target = backup_root / stamp
    target.mkdir(parents=True, exist_ok=False)

    db_target = target / "catbot.db"
    await _snapshot_database(settings.database_path, db_target)
    _copy_uploads(settings.upload_dir, target / "uploads")
    _prune_backups(backup_root, settings.backup_keep)
    logger.info("Backup written to %s", target)
    return target


async def _snapshot_database(source: Path, destination: Path) -> None:
    if not source.exists():
        raise FileNotFoundError(f"Database file not found: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(_backup_sqlite_file, source, destination)


def _backup_sqlite_file(source: Path, destination: Path) -> None:
    source_conn = sqlite3.connect(source, timeout=5)
    destination_conn = sqlite3.connect(destination)
    try:
        source_conn.backup(destination_conn)
    finally:
        destination_conn.close()
        source_conn.close()


def _copy_uploads(source: Path, destination: Path) -> None:
    if source.exists():
        shutil.copytree(source, destination)
        return
    destination.mkdir(parents=True, exist_ok=True)


def _prune_backups(backup_root: Path, keep: int) -> None:
    if keep < 1 or not backup_root.exists():
        return
    backups = sorted(path for path in backup_root.iterdir() if path.is_dir())
    for old in backups[:-keep]:
        shutil.rmtree(old)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(create_backup())


if __name__ == "__main__":
    main()
