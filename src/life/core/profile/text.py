"""The profile as text: the dictionary of fields and a member's values for a prompt, a value as the
member reads it, and the check on the values a model proposes (each must quote what was said)."""

from __future__ import annotations

import json
import logging
from typing import Any

from life.core import config
from life.core.evidence import quote_in_text
from life.core.profile import fields

log = logging.getLogger("life.profile")

NOTE_KEYS = {"dependents_note", "planned_events_note", "focus_note", "other_income_note"}


def display_value(field: fields.Field, value: Any) -> str:
    """A profile value as the owner reads it."""
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "없음"
    if field.type == "money" and isinstance(value, int):
        return f"{value:,}원"
    return f"{value}{field.unit}" if field.unit and isinstance(value, int) else str(value)


def profile_json_text(profile: dict[str, Any]) -> str:
    """The profile as a model reads it for a judgement or an answer: JSON, with what today's date
    makes of it (ages) worked out."""
    return json.dumps(fields.profile_for_llm(profile, as_of=config.today_local()), ensure_ascii=False)


def dictionary_text() -> str:
    lines = []
    for f in fields.INPUT_FIELDS:
        parts = [f"- {f.key} ({f.type}): {f.label}"]
        if f.options:
            parts.append("선택지: " + ", ".join(f.options))
        if f.unit:
            parts.append("단위: " + f.unit)
        if f.help:
            parts.append(f.help)
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def profile_lines(profile: dict) -> str:
    lines = []
    for f in fields.INPUT_FIELDS:
        if f.key in profile:
            value = profile[f.key]
            text = json.dumps(value, ensure_ascii=False) if f.key in NOTE_KEYS else display_value(f, value)
            lines.append(f"- {f.key}: {text}")
    return "\n".join(lines) if lines else "없음"


def parse_json(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def quote_source(quote: str, said: str, photos: bool) -> str | None:
    """'words' when the quote is in what the member wrote or in the documents they sent;
    'photo' when it is not but the message came with photos (then it is what the model read in
    them, which code cannot check: the card marks it so the member looks); else None (dropped)."""
    if quote_in_text(quote, said):
        return "words"
    if photos and len(quote.strip()) >= 2:
        return "photo"
    return None


def clean_values(data: dict, profile: dict, said: str, photos: bool = False) -> list[dict]:
    kept: dict[str, dict] = {}
    for v in data.get("values") or []:
        f = fields.FIELD_BY_KEY.get(v.get("field") or "")
        if f is None or f.derived:
            continue
        try:
            value = fields.validate_value(f.key, parse_json(v.get("value_json")))
        except (ValueError, KeyError):
            log.info("dropped a %s value that does not fit the field", f.key)
            continue
        if value is None or profile.get(f.key) == value:
            continue
        quote = (v.get("quote") or "").strip()
        source = quote_source(quote, said, photos)
        if source is None:
            log.info("dropped a %s value whose quote is not in the owner's words", f.key)
            continue
        current = profile.get(f.key)
        kept[f.key] = {"field": f.key, "label": f.label, "value": value, "display": display_value(f, value),
                       "current": None if current is None else display_value(f, current), "quote": quote}
        if source == "photo":
            kept[f.key]["from_photo"] = True
    return list(kept.values())
