"""Tests for admin login, CSRF, rate limits, and message editing."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from app.config import get_settings
from app.db import reset_db_for_tests
from app.web.app import create_web_app
from app.web.login_limit import LOGIN_FAILURE_THRESHOLD
from fastapi.testclient import TestClient
from PIL import Image
from tests.conftest import TEST_ADMIN_PASSWORD, extract_csrf


@pytest.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, security_env):
    get_settings.cache_clear()
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "web.db"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    database = reset_db_for_tests(tmp_path / "web.db")
    await database.init()
    await database.create_cat("Сонный кот", "спит", 1, None, True, 1)
    with TestClient(create_web_app()) as test_client:
        yield test_client
    get_settings.cache_clear()


def login(client: TestClient, password: str = TEST_ADMIN_PASSWORD) -> None:
    page = client.get("/login")
    token = extract_csrf(page.text)
    response = client.post(
        "/login",
        data={"password": password, "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_login_required(client: TestClient):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_csrf_rejects_login_without_token(client: TestClient):
    response = client.post(
        "/login",
        data={"password": TEST_ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 403


def test_login_rate_limit_after_failures(client: TestClient):
    for _ in range(LOGIN_FAILURE_THRESHOLD):
        page = client.get("/login")
        token = extract_csrf(page.text)
        client.post(
            "/login",
            data={"password": "wrong-password", "csrf_token": token},
            follow_redirects=False,
        )
    page = client.get("/login")
    token = extract_csrf(page.text)
    blocked = client.post(
        "/login",
        data={"password": "wrong-password", "csrf_token": token},
        follow_redirects=False,
    )
    assert blocked.status_code == 303
    page_ok = client.get("/login")
    token_ok = extract_csrf(page_ok.text)
    still_blocked = client.post(
        "/login",
        data={"password": TEST_ADMIN_PASSWORD, "csrf_token": token_ok},
        follow_redirects=False,
    )
    assert still_blocked.status_code == 303
    assert still_blocked.headers["location"] == "/login"


def test_health_localhost_only_behavior():
    app = create_web_app()
    with TestClient(app) as remote_client:
        assert remote_client.get("/health").status_code == 404


def test_openapi_disabled(client: TestClient):
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/docs").status_code == 404


def test_admin_can_edit_cat_and_messages(client: TestClient):
    login(client)

    cats = client.get("/cats")
    assert cats.status_code == 200
    assert "Сонный кот" in cats.text

    messages_page = client.get("/messages")
    csrf = extract_csrf(messages_page.text)
    saved = client.post(
        "/messages",
        data={
            "csrf_token": csrf,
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
    login(client)
    form = client.get("/cats/new")
    csrf = extract_csrf(form.text)
    source = BytesIO()
    Image.new("RGB", (800, 420), (40, 90, 70)).save(source, format="JPEG")
    source.seek(0)
    created = client.post(
        "/cats/new",
        data={
            "csrf_token": csrf,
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


def test_spoofed_image_upload_is_rejected(client: TestClient, tmp_path: Path):
    login(client)
    form = client.get("/cats/new")
    csrf = extract_csrf(form.text)
    created = client.post(
        "/cats/new",
        data={
            "csrf_token": csrf,
            "name": "Подделка",
            "description": "тест",
            "weight": "1",
            "sort_order": "1",
            "enabled": "on",
        },
        files={"image": ("fake.jpg", b"<html>nope</html>", "image/jpeg")},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "JPG, PNG или WEBP" in created.text
    uploads = list((tmp_path / "uploads").glob("*"))
    assert uploads == []


def test_secure_cookie_middleware_adds_secure_on_https():
    from app.web.secure_session import SecureSessionCookieMiddleware

    captured: list[bytes] = []

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"set-cookie", b"session=abc; Path=/; HttpOnly; SameSite=lax"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    middleware = SecureSessionCookieMiddleware(app)
    scope = {
        "type": "http",
        "scheme": "https",
        "headers": [],
        "method": "GET",
        "path": "/",
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            for _name, value in message["headers"]:
                if value.startswith(b"session="):
                    captured.append(value)

    import asyncio

    asyncio.run(middleware(scope, receive, send))
    assert captured
    assert b"; Secure" in captured[0]
