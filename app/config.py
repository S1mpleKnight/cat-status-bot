"""Application settings loaded from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = ""
    admin_password: str = "change-me"
    timezone: str = "Europe/Warsaw"
    web_host: str = "127.0.0.1"
    web_port: int = 8741
    database_path: Path = Path("data/catbot.db")
    upload_dir: Path = Path("data/uploads")
    backup_dir: Path = Path("data/backups")
    backup_keep: int = 14
    seed_image_dir: Path = Path("app/seed_images")
    session_secret: str = "cat-of-the-day-local-session"


@lru_cache
def get_settings() -> Settings:
    return Settings()
