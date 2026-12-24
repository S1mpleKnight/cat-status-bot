"""Shared security helpers for the web admin and startup checks."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from starlette.requests import Request

LEGACY_SESSION_SECRET = "cat-of-the-day-local-session"
DEFAULT_ADMIN_PASSWORD = "change-me"
MIN_ADMIN_PASSWORD_LENGTH = 12
MIN_SESSION_SECRET_LENGTH = 32


def validate_security_config(
    *,
    admin_password: str,
    session_secret: str,
) -> None:
    """Reject weak or missing admin credentials before the process starts."""
    problems: list[str] = []
    if not admin_password.strip():
        problems.append("ADMIN_PASSWORD is required")
    elif admin_password == DEFAULT_ADMIN_PASSWORD:
        problems.append("ADMIN_PASSWORD must not be the default change-me")
    elif len(admin_password) < MIN_ADMIN_PASSWORD_LENGTH:
        problems.append(
            f"ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters"
        )

    if not session_secret.strip():
        problems.append("SESSION_SECRET is required")
    elif session_secret == LEGACY_SESSION_SECRET:
        problems.append("SESSION_SECRET must not be the legacy default")
    elif len(session_secret) < MIN_SESSION_SECRET_LENGTH:
        problems.append(
            f"SESSION_SECRET must be at least {MIN_SESSION_SECRET_LENGTH} characters"
        )

    if problems:
        raise RuntimeError("Invalid security configuration: " + "; ".join(problems))


def passwords_match(provided: str, expected: str) -> bool:
    """Compare passwords in constant time after UTF-8 encoding."""
    return secrets.compare_digest(
        provided.encode("utf-8"),
        expected.encode("utf-8"),
    )


def is_loopback_client(request: Request) -> bool:
    """Return True when the request comes from the local loopback interface."""
    if request.client is None:
        return False
    return request.client.host in {"127.0.0.1", "::1"}


def client_ip(request: Request) -> str:
    """Return the best-effort client IP, including common proxy headers."""
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client is None:
        return "unknown"
    return request.client.host


def request_is_https(request: Request) -> bool:
    """Return True when the request used HTTPS directly or via a proxy."""
    if request.url.scheme == "https":
        return True
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https"


def ensure_csrf_token(session: dict) -> str:
    """Return the session CSRF token, creating one when it is missing."""
    token = session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def csrf_valid(request: Request, form_token: str | None) -> bool:
    """Return True when the form token matches the session CSRF token."""
    if not form_token:
        return False
    session_token = request.session.get("csrf_token")
    if not isinstance(session_token, str) or not session_token:
        return False
    return secrets.compare_digest(form_token, session_token)
