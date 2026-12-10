"""먼저 말 거는 비서: two small helpers its modules share."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from life.core import config


def clip(text: Any, n: int) -> str:
    """One line of at most n characters (the last one an ellipsis when cut)."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def days_since(iso: str | None, today: date) -> int | None:
    """Whole days from a stored timestamp to today (Asia/Seoul); None when it cannot be read."""
    if not iso:
        return None
    try:
        at = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is not None:
        at = at.astimezone(config.TZ)
    return (today - at.date()).days
