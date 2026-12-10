"""The stock_trends table: one row per ticker a member asked about. docs/impl/35-apps-stocks.md

It is the trend worker's queue (queued → running → done | error) and keeps what was gathered
(sources_json) and written (result_json), so the page and the chat read a trend again without another
model call.

The table is in the family's file (me.db, version 9). A member's connection has that file attached and
finds the table by its plain name, so every function here takes either connection.
"""

from __future__ import annotations

import json
from typing import Any

from life.core import config

WAITING = ("queued", "running")  # not finished yet: what a member may have 3 of at once


def _row(r) -> dict:
    d = dict(r)
    d["sources"] = json.loads(d.pop("sources_json") or "null") or {}
    d["result"] = json.loads(d.pop("result_json") or "null")
    return d


def create(conn, member_id: int, query: str, name: str | None = None) -> int:
    """query: a code ("005930", "NVDA") or the words typed; name: the stock's name when the member
    picked it from the suggestions (it stands when Yahoo does not know the code)."""
    cur = conn.execute("INSERT INTO stock_trends (member_id, query, name, status, progress, created_at) "
                       "VALUES (?, ?, ?, 'queued', '기다리는 중이에요', ?)",
                       (member_id, query, name or None, config.now_iso()))
    conn.commit()
    return int(cur.lastrowid)


def get(conn, trend_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM stock_trends WHERE id = ?", (trend_id,)).fetchone()
    return _row(r) if r else None


def list_for(conn, member_id: int, limit: int = 20) -> list[dict]:
    rows = conn.execute("SELECT * FROM stock_trends WHERE member_id = ? ORDER BY id DESC LIMIT ?",
                        (member_id, limit)).fetchall()
    return [_row(r) for r in rows]


def recent_done(conn, member_id: int, limit: int = 5) -> list[dict]:
    rows = conn.execute("SELECT * FROM stock_trends WHERE member_id = ? AND status = 'done' "
                        "ORDER BY id DESC LIMIT ?", (member_id, limit)).fetchall()
    return [_row(r) for r in rows]


class TrendGone(Exception):
    """The trend was deleted while the worker had it: the job stops (before the model call if it can)."""


def set_values(conn, trend_id: int, **values: Any) -> None:
    """Write columns of one trend. TrendGone when the row is no longer there."""
    cols = ", ".join(f"{k} = ?" for k in values)
    cur = conn.execute(f"UPDATE stock_trends SET {cols} WHERE id = ?", (*values.values(), trend_id))
    conn.commit()
    if cur.rowcount == 0:
        raise TrendGone(trend_id)


def delete(conn, member_id: int, trend_id: int) -> bool:
    """Deletes one of the member's trends (any status; a running one stops at its next step).
    False when there is no such trend of theirs."""
    cur = conn.execute("DELETE FROM stock_trends WHERE id = ? AND member_id = ?", (trend_id, member_id))
    conn.commit()
    return cur.rowcount > 0


def recover(conn) -> int:
    """Trends left running by a server that went down are failed (one worker runs them, so when it
    starts none can be running). Returns how many."""
    cur = conn.execute("UPDATE stock_trends SET status = 'error', error = '중간에 멈췄어요. 다시 찾아 주세요.', "
                       "progress = NULL, finished_at = ? WHERE status = 'running'", (config.now_iso(),))
    conn.commit()
    return cur.rowcount


def claim(conn) -> dict | None:
    """The oldest queued trend, marked running."""
    r = conn.execute("SELECT * FROM stock_trends WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    if r is None:
        return None
    conn.execute("UPDATE stock_trends SET status = 'running' WHERE id = ? AND status = 'queued'", (r["id"],))
    conn.commit()
    return _row(r)
