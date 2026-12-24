"""Tests for admin login, CSRF, rate limits, cat cards, and message editing."""

from __future__ import annotations

import re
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


def csrf_from(client: TestClient, path: str) -> str:
    page = client.get(path)
    return extract_csrf(page.text)


def _card_payload(**overrides: str) -> dict[str, str]:
    payload = {
        "name": "Новый кот",
        "character": "Спокойный наблюдатель",
        "main_phrase": "Сегодня можно не спешить.",
        "forecast": "К вечеру захочется плед и чай.",
        "mood_min": "40",
        "mood_max": "80",
        "luck_min": "10",
        "luck_max": "60",
        "sanity_min": "20",
        "sanity_max": "70",
        "custom1_emoji": "🫖",
        "custom1_label": "Чайность",
        "custom1_min": "15",
        "custom1_max": "90",
        "custom2_emoji": "📦",
        "custom2_label": "Коробковость",
        "custom2_min": "5",
        "custom2_max": "55",
        "weight": "2",
        "sort_order": "3",
        "enabled": "on",
    }
    payload.update(overrides)
    return payload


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


def test_new_cat_form_shows_card_fields(client: TestClient):
    login(client)
    page = client.get("/cats/new")
    assert page.status_code == 200
    for field in (
        'name="name"',
        'name="character"',
        'name="main_phrase"',
        'name="extra_phrases"',
        'name="forecast"',
        'name="mood_min"',
        'name="luck_max"',
        'name="sanity_min"',
        'name="custom1_emoji"',
        'name="custom2_label"',
        'name="image"',
        'name="weight"',
        'name="sort_order"',
        'name="enabled"',
        'name="csrf_token"',
    ):
        assert field in page.text
    assert "crop.js" not in page.text


def _created_cat_id(client: TestClient, name: str) -> int:
    listing = client.get("/cats")
    assert listing.status_code == 200
    assert name in listing.text
    ids = [int(value) for value in re.findall(r'href="/cats/(\d+)"', listing.text)]
    assert ids
    for cat_id in ids:
        page = client.get(f"/cats/{cat_id}")
        if f'value="{name}"' in page.text:
            return cat_id
    raise AssertionError(f"cat {name} was not found")


def test_admin_can_create_and_edit_full_cat_card(client: TestClient):
    login(client)
    created = client.post(
        "/cats/new",
        data={
            **_card_payload(),
            "csrf_token": csrf_from(client, "/cats/new"),
            "extra_phrases": ["Можно мурлыкать.", "Не открывать холодильник."],
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "Кот добавлен." in created.text
    assert "Новый кот" in created.text
    assert "Спокойный наблюдатель" in created.text

    cat_id = _created_cat_id(client, "Новый кот")
    edit_page = client.get(f"/cats/{cat_id}")
    assert edit_page.status_code == 200
    assert "Сегодня можно не спешить." in edit_page.text
    assert "Можно мурлыкать." in edit_page.text
    assert "Не открывать холодильник." in edit_page.text
    assert "К вечеру захочется плед и чай." in edit_page.text
    assert "Чайность" in edit_page.text
    assert "Коробковость" in edit_page.text
    assert 'value="40"' in edit_page.text
    assert 'value="80"' in edit_page.text

    updated = client.post(
        f"/cats/{cat_id}",
        data={
            **_card_payload(
                name="Новый кот 2",
                character="Уже другой характер",
                main_phrase="Новая главная фраза.",
            ),
            "csrf_token": csrf_from(client, f"/cats/{cat_id}"),
            "extra_phrases": ["Только одна дополнительная."],
        },
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert "Изменения сохранены." in updated.text

    edited = client.get(f"/cats/{cat_id}")
    assert edited.status_code == 200
    assert 'value="Новый кот 2"' in edited.text
    assert "Уже другой характер" in edited.text
    assert "Новая главная фраза." in edited.text
    assert "Только одна дополнительная." in edited.text
    assert "Можно мурлыкать." not in edited.text


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("name", "Укажите имя кота."),
        ("character", "Укажите характер кота."),
        ("main_phrase", "Укажите главную фразу."),
        ("forecast", "Укажите прогноз."),
        ("mood_min", "Укажите диапазон процентов для «Настроение»."),
        ("luck_max", "Укажите диапазон процентов для «Удача»."),
        ("sanity_min", "Укажите диапазон процентов для «Адекватность»."),
        ("custom1_min", "Укажите диапазон процентов для «Чайность»."),
        ("custom2_max", "Укажите диапазон процентов для «Коробковость»."),
    ],
)
def test_cat_card_cannot_save_without_required_fields(
    client: TestClient, field: str, message: str
):
    login(client)
    payload = _card_payload()
    payload[field] = ""
    payload["csrf_token"] = csrf_from(client, "/cats/new")
    response = client.post("/cats/new", data=payload, follow_redirects=False)
    assert response.status_code == 200
    assert message in response.text
    cats = client.get("/cats")
    assert "Новый кот" not in cats.text


def test_custom_stat_requires_emoji_and_label(client: TestClient):
    login(client)
    missing_emoji = client.post(
        "/cats/new",
        data={
            **_card_payload(custom1_emoji=""),
            "csrf_token": csrf_from(client, "/cats/new"),
        },
        follow_redirects=False,
    )
    assert missing_emoji.status_code == 200
    assert "эмодзи" in missing_emoji.text

    missing_label = client.post(
        "/cats/new",
        data={
            **_card_payload(custom2_label=""),
            "csrf_token": csrf_from(client, "/cats/new"),
        },
        follow_redirects=False,
    )
    assert missing_label.status_code == 200
    assert "название" in missing_label.text


def test_percent_range_must_stay_within_bounds(client: TestClient):
    login(client)
    too_high = client.post(
        "/cats/new",
        data={
            **_card_payload(mood_max="140"),
            "csrf_token": csrf_from(client, "/cats/new"),
        },
        follow_redirects=False,
    )
    assert too_high.status_code == 200
    assert "не может быть больше 100" in too_high.text

    inverted = client.post(
        "/cats/new",
        data={
            **_card_payload(luck_min="80", luck_max="10"),
            "csrf_token": csrf_from(client, "/cats/new"),
        },
        follow_redirects=False,
    )
    assert inverted.status_code == 200
    assert "не может быть больше максимума" in inverted.text


def test_uploaded_cat_image_keeps_aspect_ratio(client: TestClient, tmp_path: Path):
    login(client)
    source = BytesIO()
    Image.new("RGB", (800, 420), (40, 90, 70)).save(source, format="JPEG")
    source.seek(0)
    created = client.post(
        "/cats/new",
        data={**_card_payload(), "csrf_token": csrf_from(client, "/cats/new")},
        files={"image": ("wide.jpg", source, "image/jpeg")},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "Картинка сохранена как WEBP" in created.text
    uploads = list((tmp_path / "uploads").glob("*.webp"))
    assert len(uploads) == 1
    with Image.open(uploads[0]) as image:
        assert image.size == (800, 420)
        assert image.format == "WEBP"


def test_uploaded_cat_image_shrinks_long_side_over_1280(
    client: TestClient, tmp_path: Path
):
    login(client)
    source = BytesIO()
    Image.new("RGB", (1600, 800), (40, 90, 70)).save(source, format="JPEG")
    source.seek(0)
    created = client.post(
        "/cats/new",
        data={
            **_card_payload(name="Широкий кот"),
            "csrf_token": csrf_from(client, "/cats/new"),
        },
        files={"image": ("wide.jpg", source, "image/jpeg")},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "Картинка сохранена как WEBP" in created.text
    uploads = list((tmp_path / "uploads").glob("*.webp"))
    assert len(uploads) == 1
    with Image.open(uploads[0]) as image:
        assert image.size == (1280, 640)
        assert image.format == "WEBP"


def test_spoofed_image_upload_is_rejected(client: TestClient, tmp_path: Path):
    login(client)
    created = client.post(
        "/cats/new",
        data={
            **_card_payload(name="Подделка"),
            "csrf_token": csrf_from(client, "/cats/new"),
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
