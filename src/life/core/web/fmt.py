"""Template filters: Korean dates, D-day labels, safe links."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

from markupsafe import Markup, escape

from life.core import config

_BOLD = re.compile(r"\*\*(?=\S)([^\n]+?)(?<=\S)\*\*")


def parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def kdate(value: Any) -> str:
    """'2026-12-31' -> '12월 31일' (with the year when it is not the current year)."""
    d = parse_date(value)
    if d is None:
        return str(value) if value else ""
    if d.year != config.today_local().year:
        return f"{d.year}년 {d.month}월 {d.day}일"
    return f"{d.month}월 {d.day}일"


def days_until(value: Any) -> int | None:
    d = parse_date(value)
    return None if d is None else (d - config.today_local()).days


def dday(value: Any) -> str:
    n = days_until(value)
    if n is None:
        return ""
    if n == 0:
        return "D-DAY"
    return f"D-{n}" if n > 0 else f"D+{-n}"


def dday_class(value: Any) -> str:
    n = days_until(value)
    if n is None:
        return ""
    if n < 0:
        return "due-past"
    if n <= 3:
        return "due-soon"
    if n <= 14:
        return "due-near"
    return ""


def kdatetime(value: Any) -> str:
    """UTC ISO timestamp with a trailing Z -> local (Asia/Seoul) '12월 3일 10:22'."""
    if not value or not isinstance(value, str):
        return ""
    try:
        moment = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return value
    local = moment.astimezone(config.TZ)
    return f"{kdate(local.date())} {local.hour:02d}:{local.minute:02d}"


def kstamp(value: Any) -> str:
    """Any ISO timestamp (Z, an offset or none = local; fractions allowed) -> local '12월 8일 00:10'."""
    if not value or not isinstance(value, str):
        return ""
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return kdate(value)
    if moment.tzinfo is not None:
        moment = moment.astimezone(config.TZ)
    return f"{kdate(moment.date())} {moment.hour:02d}:{moment.minute:02d}"


def safe_url(value: Any) -> str:
    """Only http(s) links are rendered as links; anything else becomes '#'."""
    if isinstance(value, str) and value.strip().lower().startswith(("http://", "https://")):
        return value.strip()
    return "#"


def emph(value: Any) -> Markup:
    """Escaped text in which `**phrase**` becomes <strong>. An answer marks its key phrase that
    way, and the bare asterisks read as noise on a phone. Everything else stays plain text: the
    text is escaped first, so the only tags in the result are the ones put in here."""
    text = str(escape("" if value is None else str(value)))
    return Markup(_BOLD.sub(r"<strong>\1</strong>", text))


def ktokens(value: Any) -> str:
    """Token counts the Korean way: 4,500 / 12.3만 / 1.2억."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return "" if value is None else str(value)
    if n < 10_000:
        return f"{n:,}"
    if n < 100_000_000:
        return f"{n / 10_000:.1f}".rstrip("0").rstrip(".") + "만"
    return f"{n / 100_000_000:.2f}".rstrip("0").rstrip(".") + "억"


def group_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "" if value is None else str(value)
