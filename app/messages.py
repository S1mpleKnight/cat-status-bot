"""Safe rendering of bot message templates."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping

PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
ALLOWED_PLACEHOLDERS = {
    "user",
    "cat",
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


def escape_html(value: str) -> str:
    return html.escape(value, quote=False)


def render_template(
    template: str, values: Mapping[str, object], escape: bool = True
) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in ALLOWED_PLACEHOLDERS:
            return match.group(0)
        raw = values.get(key, "")
        text = "" if raw is None else str(raw)
        return escape_html(text) if escape else text

    return PLACEHOLDER_RE.sub(replace, template)


def validate_template(template: str) -> list[str]:
    unknown = []
    for match in PLACEHOLDER_RE.finditer(template):
        key = match.group(1)
        if key not in ALLOWED_PLACEHOLDERS and key not in unknown:
            unknown.append(key)
    return unknown
