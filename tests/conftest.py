"""Shared test environment defaults."""

from __future__ import annotations

import re

import pytest
from app.config import get_settings

TEST_ADMIN_PASSWORD = "test-admin-pass"
TEST_SESSION_SECRET = "test-session-secret-32chars-minimum"


@pytest.fixture(autouse=True)
def _test_security_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", TEST_ADMIN_PASSWORD)
    monkeypatch.setenv("SESSION_SECRET", TEST_SESSION_SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def security_env(_test_security_env) -> None:
    """Alias for tests that declare an explicit security env dependency."""


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html, re.IGNORECASE)
    if match is None:
        raise AssertionError("csrf_token hidden field not found")
    return match.group(1)
