"""Tests for admin login and message editing."""

from io import BytesIO
from pathlib import Path

import pytest
from app.config import get_settings
from app.db import reset_db_for_tests
from app.web.app import create_web_app
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()
    monkeypatch.setenv("ADMIN_PASSWORD", "secret-pass")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "web.db"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    database = reset_db_for_tests(tmp_path / "web.db")
    await database.init()
    await database.create_cat("Сонный кот", "спит", 1, None, True, 1)
    with TestClient(create_web_app()) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_login_required(client: TestClient):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_admin_can_edit_cat_and_messages(client: TestClient):
    login = client.post(
        "/login", data={"password": "secret-pass"}, follow_redirects=False
    )
    assert login.status_code == 303

    cats = client.get("/cats")
    assert cats.status_code == 200
    assert "Сонный кот" in cats.text

    saved = client.post(
        "/messages",
        data={
            "first_roll": "{user}, ты {cat}",
            "repeat_roll": "{user}, всё ещё {cat}",
            "chat_board_header": "Коты {date}",
            "chat_board_line": "{user}: {cat}",
            "chat_board_empty": "пусто",
            "no_cats": "нет котов",
            "stats_header": "стата",
            "stats_line": "{cat} {count}",
            "stats_empty": "нет",
            "help": "справка",
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "Сообщения сохранены" in saved.text


def test_uploaded_cat_image_becomes_sticker(client: TestClient, tmp_path: Path):
    client.post("/login", data={"password": "secret-pass"}, follow_redirects=False)
    source = BytesIO()
    Image.new("RGB", (800, 420), (40, 90, 70)).save(source, format="JPEG")
    source.seek(0)
    created = client.post(
        "/cats/new",
        data={
            "name": "Новый кот",
            "description": "тест",
            "weight": "1",
            "sort_order": "1",
            "enabled": "on",
        },
        files={"image": ("wide.jpg", source, "image/jpeg")},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "512×512" in created.text
    uploads = list((tmp_path / "uploads").glob("*.webp"))
    assert len(uploads) == 1
    with Image.open(uploads[0]) as image:
        assert image.size == (512, 512)
        assert image.format == "WEBP"
