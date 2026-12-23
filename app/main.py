"""Start the Telegram bot and the local admin UI together."""

from __future__ import annotations

import asyncio
import logging

import uvicorn
from aiogram import Bot

from app.bot.handlers import create_dispatcher, setup_bot_commands
from app.config import get_settings
from app.db import get_db
from app.security import validate_security_config
from app.seed import seed_defaults
from app.web.app import create_web_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("catbot")


async def run_web() -> None:
    settings = get_settings()
    config = uvicorn.Config(
        create_web_app(),
        host=settings.web_host,
        port=settings.web_port,
        log_level="info",
    )
    server = uvicorn.Server(config)
    await server.serve()


async def run_bot() -> None:
    settings = get_settings()
    bot = Bot(settings.bot_token)
    dispatcher = create_dispatcher()
    await setup_bot_commands(bot)
    logger.info("Telegram bot started in polling mode")
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()


async def async_main() -> None:
    settings = get_settings()
    validate_security_config(
        admin_password=settings.admin_password,
        session_secret=settings.session_secret,
    )
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)

    db = get_db()
    await db.init()
    stored_timezone = await db.get_setting("timezone")
    if stored_timezone == "Europe/Warsaw" and settings.timezone != stored_timezone:
        # First boot can override the schema default from TIMEZONE.
        existing_rolls = await db.stats_overview()
        if existing_rolls["total_rolls"] == 0:
            await db.set_setting("timezone", settings.timezone)
    await seed_defaults(db)

    web_task = asyncio.create_task(run_web(), name="web")
    logger.info("Admin UI: http://%s:%s", settings.web_host, settings.web_port)

    if settings.bot_token:
        bot_task = asyncio.create_task(run_bot(), name="bot")
        done, pending = await asyncio.wait(
            {web_task, bot_task},
            return_when=asyncio.FIRST_EXCEPTION,
        )
        for task in pending:
            task.cancel()
        for task in done:
            exc = task.exception()
            if exc:
                raise exc
        return

    logger.warning("BOT_TOKEN is empty; running admin UI only")
    await web_task


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
