"""The words of 정부 혜택's push: which benefits of a briefing are named, a short line each.

Two pushes carry them: the assistant's morning push (report.py hands the lines over as its Digest)
and the app's own, sent by the nightly run when the morning push has already gone
(pipeline/daily.py). Sending itself is life.core.push. docs/impl/30-apps-benefits.md
"""

from __future__ import annotations

from datetime import date

from life.core import push

PUSHED_SECTIONS = {"urgent": None, "new": "새로", "changed": "바뀜"}  # None: the due day is the label


def briefing_lines(briefing: dict | None, limit: int = push.PUSH_LINES) -> list[str]:
    """The benefits a briefing pushes, one short line each: the entries that counted toward its
    notify_count (grade 1, or not graded yet) in the due-soon, new and changed parts."""
    body = (briefing or {}).get("body") or {}
    try:
        day = date.fromisoformat(body.get("day") or "")
    except ValueError:
        day = None
    out: list[str] = []
    for section in body.get("sections") or []:
        if section.get("id") not in PUSHED_SECTIONS:
            continue
        for e in section.get("entries") or []:
            if e.get("grade") not in (1, None):
                continue
            label = PUSHED_SECTIONS[section["id"]]
            if label is None:
                try:
                    label = push.dday_label((date.fromisoformat(e.get("due") or "") - day).days) if day else "기한"
                except ValueError:
                    label = "기한"
            out.append(push.clip(f"{label} · {e.get('headline') or e.get('title') or ''}"))
            if len(out) >= limit:
                return out
    return out


def send_briefing_push(me_conn, briefing: dict) -> dict:
    """The app's own push of a briefing: the count, then the lines. Returns life.core.push.send_push's
    {sent, removed, failed}."""
    count = int(briefing.get("notify_count") or 0)
    lines = [f"확인할 혜택 {count}건"] + briefing_lines(briefing)
    payload = {"title": "오늘 브리핑", "body": "\n".join(lines), "url": "/briefing", "tag": "briefing"}
    return push.send_push(me_conn, payload)
