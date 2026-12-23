"""Telegram command and callback handlers."""

from __future__ import annotations

from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

from app.db import DailyRoll, Database, get_db
from app.messages import render_template
from app.rolls import get_or_create_roll, today_in_timezone

router = Router()


def cat_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Какой я сегодня кот?", callback_data="roll_cat"
                )
            ],
            [
                InlineKeyboardButton(text="Коты чата", callback_data="chat_cats"),
                InlineKeyboardButton(text="Статистика", callback_data="chat_stats"),
            ],
        ]
    )


def display_name(user: User) -> str:
    if user.full_name:
        return user.full_name
    if user.username:
        return f"@{user.username}"
    return str(user.id)


def chat_title(message: Message) -> str | None:
    chat = message.chat
    if chat.title:
        return chat.title
    if chat.full_name:
        return chat.full_name
    return None


async def send_roll(target: Message, user: User, db: Database) -> None:
    try:
        result = await get_or_create_roll(
            db,
            chat_id=target.chat.id,
            chat_title=chat_title(target),
            user_id=user.id,
            username=user.username,
            display_name=display_name(user),
        )
    except ValueError:
        text = await db.get_template("no_cats")
        await target.answer(text)
        return

    template_key = "first_roll" if result.is_new else "repeat_roll"
    template = await db.get_template(template_key)
    tz_name = await db.get_setting("timezone", "Europe/Warsaw")
    text = render_template(
        template,
        {
            "user": display_name(user),
            "cat": result.roll.cat_name,
            "description": result.roll.cat_description,
            "date": today_in_timezone(tz_name),
            "chat": chat_title(target) or "",
        },
    )
    sent = await send_roll_photo(target, db, result.roll, text)
    if sent:
        return
    await target.answer(text, parse_mode="HTML", reply_markup=cat_keyboard())


async def send_roll_photo(
    target: Message,
    db: Database,
    roll: DailyRoll,
    text: str,
) -> bool:
    """Send the cat photo, reusing a stored Telegram file_id when possible."""
    file_id = roll.cat_telegram_file_id
    if file_id:
        try:
            await target.answer_photo(
                file_id,
                caption=text,
                parse_mode="HTML",
                reply_markup=cat_keyboard(),
            )
            return True
        except TelegramBadRequest:
            await db.set_cat_telegram_file_id(roll.cat_id, None)

    image_path = roll.cat_image_path
    if not image_path or not Path(image_path).exists():
        return False

    sent = await target.answer_photo(
        FSInputFile(image_path),
        caption=text,
        parse_mode="HTML",
        reply_markup=cat_keyboard(),
    )
    if sent.photo:
        await db.set_cat_telegram_file_id(roll.cat_id, sent.photo[-1].file_id)
    return True


async def send_chat_board(target: Message, db: Database) -> None:
    tz_name = await db.get_setting("timezone", "Europe/Warsaw")
    roll_date = today_in_timezone(tz_name)
    rolls = await db.list_chat_rolls(target.chat.id, roll_date)
    if not rolls:
        await target.answer(await db.get_template("chat_board_empty"))
        return
    header = render_template(
        await db.get_template("chat_board_header"),
        {"date": roll_date, "chat": target.chat.title or ""},
    )
    line_template = await db.get_template("chat_board_line")
    lines = [
        render_template(
            line_template,
            {
                "user": roll.display_name,
                "cat": roll.cat_name,
                "description": roll.cat_description,
                "date": roll_date,
            },
        )
        for roll in rolls
    ]
    await target.answer("\n".join([header, *lines]), parse_mode="HTML")


async def send_stats(target: Message, db: Database) -> None:
    rows = await db.stats_by_cat(chat_id=target.chat.id)
    if not rows:
        await target.answer(await db.get_template("stats_empty"))
        return
    total = sum(int(row["count"]) for row in rows)
    header = await db.get_template("stats_header")
    line_template = await db.get_template("stats_line")
    lines = [header]
    for row in rows:
        percent = round(100 * int(row["count"]) / total) if total else 0
        lines.append(
            render_template(
                line_template,
                {
                    "cat": row["cat_name"],
                    "count": row["count"],
                    "percent": percent,
                },
            )
        )
    lines.append(f"Всего выпадений в этом чате: {total}")
    await target.answer("\n".join(lines), parse_mode="HTML")


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    db = get_db()
    title = await db.get_setting("bot_title", "Какой ты сегодня кот")
    help_text = await db.get_template("help")
    await message.answer(
        f"<b>{title}</b>\n\n{help_text}",
        parse_mode="HTML",
        reply_markup=cat_keyboard(),
    )


@router.message(Command("help", "помощь"))
async def cmd_help(message: Message) -> None:
    db = get_db()
    await message.answer(await db.get_template("help"), reply_markup=cat_keyboard())


@router.message(Command("cat", "кот", "kot", "me"))
async def cmd_cat(message: Message) -> None:
    if message.from_user is None:
        return
    await send_roll(message, message.from_user, get_db())


@router.message(Command("cats", "коты"))
async def cmd_cats(message: Message) -> None:
    await send_chat_board(message, get_db())


@router.message(Command("stats", "стата", "статистика"))
async def cmd_stats(message: Message) -> None:
    await send_stats(message, get_db())


@router.callback_query(F.data == "roll_cat")
async def cb_roll(callback: CallbackQuery) -> None:
    if callback.message is None or callback.from_user is None:
        await callback.answer()
        return
    await send_roll(callback.message, callback.from_user, get_db())
    await callback.answer()


@router.callback_query(F.data == "chat_cats")
async def cb_cats(callback: CallbackQuery) -> None:
    if callback.message is None:
        await callback.answer()
        return
    await send_chat_board(callback.message, get_db())
    await callback.answer()


@router.callback_query(F.data == "chat_stats")
async def cb_stats(callback: CallbackQuery) -> None:
    if callback.message is None:
        await callback.answer()
        return
    await send_stats(callback.message, get_db())
    await callback.answer()


def create_dispatcher() -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    return dispatcher


async def setup_bot_commands(bot: Bot) -> None:
    from aiogram.types import BotCommand

    await bot.set_my_commands(
        [
            BotCommand(command="cat", description="Какой я сегодня кот"),
            BotCommand(command="cats", description="Коты этого чата"),
            BotCommand(command="stats", description="Статистика выпадений"),
            BotCommand(command="help", description="Справка"),
        ]
    )
