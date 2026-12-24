"""Safe rendering of bot message templates."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping

PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
ALLOWED_PLACEHOLDERS = {
    "user",
    "cat",
    "character",
    "phrase",
    "extra",
    "forecast",
    "stats",
    "description",
    "character",
    "phrase",
    "phrase_main",
    "phrase_extra",
    "forecast",
    "stats",
    "label",
    "emoji",
    "date",
    "chat",
    "count",
    "percent",
}
TELEGRAM_CAPTION_LIMIT = 1024


def escape_html(value: str) -> str:
    """Escape text for Telegram HTML parse mode."""
    return html.escape(value, quote=False)


def render_template(
    template: str, values: Mapping[str, object], escape: bool = True
) -> str:
    """Fill allowed placeholders, optionally escaping inserted values."""

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in ALLOWED_PLACEHOLDERS:
            return match.group(0)
        raw = values.get(key, "")
        text = "" if raw is None else str(raw)
        return escape_html(text) if escape else text

    return PLACEHOLDER_RE.sub(replace, template)


def validate_template(template: str) -> list[str]:
    """Return unknown placeholder names found in a template."""
    unknown = []
    for match in PLACEHOLDER_RE.finditer(template):
        key = match.group(1)
        if key not in ALLOWED_PLACEHOLDERS and key not in unknown:
            unknown.append(key)
    return unknown


def split_photo_caption(text: str, short_caption: str) -> tuple[str, str | None]:
    """Keep a photo caption within Telegram's limit.

    If the full card fits, it is the caption. Otherwise the photo gets a
    short caption and the full card is returned as a follow-up message.
    """
    if len(text) <= TELEGRAM_CAPTION_LIMIT:
        return text, None
    caption = short_caption[:TELEGRAM_CAPTION_LIMIT]
    return caption, text
