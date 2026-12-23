"""Default cat deck used on the first launch."""

from __future__ import annotations

from pathlib import Path

from app.config import get_settings
from app.db import Database

DEFAULT_CATS = [
    {
        "name": "Сонный кот",
        "description": (
            "Сегодня можно всё делать медленно: моргать, пить чай и не отвечать сразу."
        ),
        "weight": 3,
        "image": "sleepy.png",
        "sort_order": 10,
    },
    {
        "name": "Охотник",
        "description": "Фокус как лазерная указка: цель видна, остальное — фон.",
        "weight": 2,
        "image": "hunter.png",
        "sort_order": 20,
    },
    {
        "name": "Диванный философ",
        "description": (
            "Сначала подумать, потом ещё раз подумать, потом решить, "
            "что диван тоже считается."
        ),
        "weight": 2,
        "image": "philosopher.png",
        "sort_order": 30,
    },
    {
        "name": "Пушистый хаос",
        "description": "Планы были. Потом появился клубок. Дальше вы знаете.",
        "weight": 2,
        "image": "chaos.png",
        "sort_order": 40,
    },
    {
        "name": "Король подоконника",
        "description": "Наблюдать за миром свысока — тоже работа, и сегодня она ваша.",
        "weight": 2,
        "image": "windowsill.png",
        "sort_order": 50,
    },
    {
        "name": "Ночной дозор",
        "description": (
            "Днём тихо, вечером идеи. Не спорьте с внутренним котом после заката."
        ),
        "weight": 2,
        "image": "night.png",
        "sort_order": 60,
    },
    {
        "name": "Мурчащий дипломат",
        "description": (
            "Сегодня получается мирить людей, даже если сами вы просто хотели тишины."
        ),
        "weight": 2,
        "image": "diplomat.png",
        "sort_order": 70,
    },
    {
        "name": "Кот-бариста",
        "description": (
            "Кофе, точные движения и лёгкое презрение к суете. "
            "Рабочий день можно начинать."
        ),
        "weight": 2,
        "image": "barista.png",
        "sort_order": 80,
    },
]


async def seed_defaults(db: Database) -> None:
    if await db.count_cats() > 0:
        return
    settings = get_settings()
    seed_dir = settings.seed_image_dir
    for item in DEFAULT_CATS:
        image_path = None
        candidate = seed_dir / item["image"]
        if candidate.exists():
            image_path = str(candidate)
        await db.create_cat(
            name=item["name"],
            description=item["description"],
            weight=item["weight"],
            image_path=image_path,
            enabled=True,
            sort_order=item["sort_order"],
        )


def seed_image_path(filename: str) -> Path:
    return get_settings().seed_image_dir / filename
