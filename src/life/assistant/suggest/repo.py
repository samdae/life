"""먼저 말 거는 비서: its tables in the member's file, and the member's answers.

nudges: one row per message the assistant sent first (an intro, or a bundle of 1-3 items).
nudge_items: the items, each with the member's reaction. member_interests: the topics the member
cares about, each with their own words as its quote. An answer also moves how often the assistant
comes (prefs).

docs/impl/43-assistant-suggest.md
"""

from __future__ import annotations

from datetime import date, timedelta

from life.assistant.suggest import prefs
from life.core import config

REACTIONS = ("acted", "liked", "dismissed")
MUTE_DAYS = 30
MAX_SEEN = 100  # messages one request may mark as seen (the chat page shows 30)
REPEAT_DAYS = 7


# --- what was sent ---------------------------------------------------------------------------------


def _items(conn, nudge_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM nudge_items WHERE nudge_id=? ORDER BY id", (nudge_id,)).fetchall()]


def list_nudges(conn, *, since: str | None = None, limit: int = 50) -> list[dict]:
    """Newest first, each with its items."""
    if since is None:
        rows = conn.execute("SELECT * FROM nudges ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM nudges WHERE created_at>=? ORDER BY id DESC LIMIT ?",
                            (since, limit)).fetchall()
    out = [dict(r) for r in rows]
    for n in out:
        n["items"] = _items(conn, n["id"])
    return out


def get_nudge(conn, nudge_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM nudges WHERE id=?", (nudge_id,)).fetchone()
    if row is None:
        return None
    n = dict(row)
    n["items"] = _items(conn, nudge_id)
    return n


def get_item(conn, item_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM nudge_items WHERE id=?", (item_id,)).fetchone()
    return dict(row) if row else None


def any_sent(conn) -> bool:
    """Whether the assistant ever wrote to this member (the first message is the intro)."""
    return conn.execute("SELECT 1 FROM nudges LIMIT 1").fetchone() is not None


def unseen(conn, today: date) -> dict | None:
    """The newest message of today or yesterday the member has not opened in the chat."""
    since = (today - timedelta(days=1)).isoformat()
    row = conn.execute("SELECT * FROM nudges WHERE seen_at IS NULL AND day>=? ORDER BY id DESC LIMIT 1",
                       (since,)).fetchone()
    return get_nudge(conn, row["id"]) if row else None


def mark_seen(conn, ids: list[int]) -> None:
    if ids:
        conn.executemany("UPDATE nudges SET seen_at=? WHERE id=? AND seen_at IS NULL",
                         [(config.now_iso(), i) for i in ids])
        conn.commit()


def save(conn, *, day: str, kind: str, intro: str, items: list[dict]) -> int:
    cur = conn.execute("INSERT INTO nudges (day, kind, intro, created_at) VALUES (?, ?, ?, ?)",
                       (day, kind, intro, config.now_iso()))
    nudge_id = cur.lastrowid
    for it in items:
        conn.execute(
            "INSERT INTO nudge_items (nudge_id, kind, topic, title, body, why, say, url, score) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (nudge_id, it["kind"], it["topic"], it["title"], it["body"], it.get("why") or "",
             it.get("say"), it.get("url"), float(it["score"])))
    conn.commit()
    return nudge_id


def mark_pushed(conn, nudge_id: int) -> None:
    conn.execute("UPDATE nudges SET pushed=1 WHERE id=?", (nudge_id,))
    conn.commit()


ANSWERED = {"acted": "해 줘를 누름", "liked": "좋아요를 누름", "dismissed": "관심 없어요를 누름"}


def history_text(conn, since: str | None) -> str:
    """What the assistant said first since `since`, for the chat's prompt. Each message and item
    carries its number (메시지 N, 항목 N): what the actions nudge.react, nudge.less and prefs.nudge
    take, so the member can answer in words what the bubble's buttons answer. An item already
    answered says so: without it, 해 줘 (which answers and then sends its words) got a nudge.react
    card for the same answer in the reply (2026-12-10)."""
    lines = []
    for n in reversed(list_nudges(conn, since=since, limit=5)):
        lines.append(f"비서(먼저 보냄, {n['day']}, 메시지 {n['id']}): {n['intro']}")
        for it in n["items"]:
            lines.append(f"  - (항목 {it['id']}) {it['title']}: {it['body']}"
                         + (f" (해 줘 = \"{it['say']}\")" if it.get("say") else "")
                         + (f" [이미 답함: {ANSWERED[it['reaction']]}]" if it.get("reaction") in ANSWERED else ""))
    return "\n".join(lines)


# --- the member's answers --------------------------------------------------------------------------


def react(conn, item_id: int, reaction: str) -> dict | None:
    """The member's answer to one item. None when the item is not theirs."""
    if reaction not in REACTIONS:
        raise ValueError("reaction")
    row = conn.execute("SELECT * FROM nudge_items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return None
    now = config.now_iso()
    conn.execute("UPDATE nudge_items SET reaction=?, reacted_at=? WHERE id=?", (reaction, now, item_id))
    conn.execute("UPDATE nudges SET answered_at=COALESCE(answered_at, ?), seen_at=COALESCE(seen_at, ?) "
                 "WHERE id=?", (now, now, row["nudge_id"]))
    conn.commit()
    if reaction in ("acted", "liked"):
        prefs.step_back(conn)
    return dict(row) | {"reaction": reaction}


def less_often(conn, nudge_id: int | None = None) -> dict:
    """덜 자주: one step fewer messages. Returns the week's cap after it."""
    prefs.step_less(conn)
    if nudge_id is not None:
        now = config.now_iso()
        conn.execute("UPDATE nudges SET answered_at=COALESCE(answered_at, ?) WHERE id=?", (now, nudge_id))
        conn.commit()
    return {"cap": prefs.weekly_cap(conn, config.today_local())}


def answer_intro(conn, nudge_id: int, level: str) -> None:
    prefs.set_prefs(conn, level=level)
    now = config.now_iso()
    conn.execute("UPDATE nudges SET answered_at=COALESCE(answered_at, ?), seen_at=COALESCE(seen_at, ?) "
                 "WHERE id=? AND kind='intro'", (now, now, nudge_id))
    conn.commit()


# --- topics that rest ------------------------------------------------------------------------------


def muted_topics(conn, today: date) -> set[str]:
    """Topics the member answered 관심 없어요 to in the last MUTE_DAYS."""
    since = (today - timedelta(days=MUTE_DAYS)).isoformat()
    return {r[0] for r in conn.execute(
        "SELECT i.topic FROM nudge_items i JOIN nudges n ON n.id=i.nudge_id "
        "WHERE i.reaction='dismissed' AND n.day>=?", (since,)).fetchall()}


def recent_topics(conn, today: date) -> set[str]:
    """Topics brought up in the last REPEAT_DAYS."""
    since = (today - timedelta(days=REPEAT_DAYS)).isoformat()
    return {r[0] for r in conn.execute(
        "SELECT i.topic FROM nudge_items i JOIN nudges n ON n.id=i.nudge_id WHERE n.day>=?", (since,)).fetchall()}


def ever_topics(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT topic FROM nudge_items").fetchall()}


# --- what the member cares about -------------------------------------------------------------------


def interests(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT topic, strength, quote, updated_at FROM member_interests ORDER BY strength DESC").fetchall()]


def replace_interests(conn, rows: list[tuple[str, float, str]]) -> None:
    """The whole list anew: (topic, strength, quote) each."""
    now = config.now_iso()
    conn.execute("DELETE FROM member_interests")
    conn.executemany("INSERT OR REPLACE INTO member_interests (topic, strength, quote, updated_at) "
                     "VALUES (?, ?, ?, ?)", [(topic, strength, quote, now) for topic, strength, quote in rows])
    conn.commit()
