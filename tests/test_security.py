"""Tests for security helpers and startup validation."""

from __future__ import annotations

import pytest
from app.config import get_settings
from app.security import (
    LEGACY_SESSION_SECRET,
    is_loopback_client,
    passwords_match,
    validate_security_config,
)
from app.web.uploads import suffix_from_magic, validate_image_bytes
from starlette.requests import Request


def _request_with_client(host: str | None) -> Request:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "path": "/health",
        "raw_path": b"/health",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [],
        "client": (host, 12345) if host else None,
        "server": ("127.0.0.1", 8741),
    }
    return Request(scope)


def test_passwords_match_utf8():
    assert passwords_match("пароль-123", "пароль-123")
    assert not passwords_match("пароль-123", "другой-пароль")


def test_is_loopback_client():
    assert is_loopback_client(_request_with_client("127.0.0.1"))
    assert is_loopback_client(_request_with_client("::1"))
    assert not is_loopback_client(_request_with_client("192.168.0.1"))
    assert not is_loopback_client(_request_with_client(None))


def test_validate_security_config_rejects_weak():
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        validate_security_config(
            admin_password="change-me",
            session_secret="a" * 32,
        )
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        validate_security_config(
            admin_password="long-enough-password",
            session_secret=LEGACY_SESSION_SECRET,
        )
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        validate_security_config(
            admin_password="long-enough-password",
            session_secret="short",
        )


def test_validate_security_config_accepts_strong():
    validate_security_config(
        admin_password="long-enough-password",
        session_secret="x" * 32,
    )


def test_startup_validation_missing_secrets(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    monkeypatch.setenv("SESSION_SECRET", "")
    get_settings.cache_clear()
    settings = get_settings()
    with pytest.raises(RuntimeError):
        validate_security_config(
            admin_password=settings.admin_password,
            session_secret=settings.session_secret,
        )
    get_settings.cache_clear()


def test_magic_bytes_accept_jpeg_png_webp():
    assert suffix_from_magic(b"\xff\xd8\xff" + b"\x00" * 8) == ".jpg"
    assert suffix_from_magic(b"\x89PNG\r\n\x1a\n" + b"\x00" * 4) == ".png"
    assert suffix_from_magic(b"RIFF" + b"\x00" * 4 + b"WEBP") == ".webp"
    assert suffix_from_magic(b"not-an-image") is None


def test_validate_image_bytes_rejects_non_image():
    with pytest.raises(ValueError, match="JPG, PNG или WEBP"):
        validate_image_bytes(b"<html>not an image</html>")
