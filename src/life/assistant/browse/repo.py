"""The browse_tasks table: one row per task a member gave the assistant to do in a browser.
docs/impl/47-assistant-browse.md

It is the browse worker's queue (queued → running → done | error | stopped) and keeps the steps taken
(steps_json) and what was found (result_json). The table is in the family's file (me.db, version 12);
a member's connection finds it by its plain name, so every function takes either connection.
"""

from __future__ import annotations

import json
from typing import Any

from life.core import config

WAITING = ("queued", "running")


def _row(r) -> dict:
    d = dict(r)
    d["steps"] = json.loads(d.pop("steps_json") or "null") or []
    d["result"] = json.loads(d.pop("result_json") or "null")
    return d


def create(conn, member_id: int, goal: str, start_url: str | None) -> int:
    cur = conn.execute("INSERT INTO browse_tasks (member_id, goal, start_url, status, progress, created_at) "
                       "VALUES (?, ?, ?, 'queued', '기다리는 중이에요', ?)",
                       (member_id, goal, start_url or None, config.now_iso()))
    conn.commit()
    return int(cur.lastrowid)


def get(conn, task_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM browse_tasks WHERE id = ?", (task_id,)).fetchone()
    return _row(r) if r else None


def list_for(conn, member_id: int, limit: int = 20) -> list[dict]:
    rows = conn.execute("SELECT * FROM browse_tasks WHERE member_id = ? ORDER BY id DESC LIMIT ?",
                        (member_id, limit)).fetchall()
    return [_row(r) for r in rows]


class TaskGone(Exception):
    """The task was deleted while the worker had it."""


def set_values(conn, task_id: int, **values: Any) -> None:
    for key in ("steps", "result"):
        if key in values:
            values[f"{key}_json"] = json.dumps(values.pop(key), ensure_ascii=False)
    cols = ", ".join(f"{k} = ?" for k in values)
    cur = conn.execute(f"UPDATE browse_tasks SET {cols} WHERE id = ?", (*values.values(), task_id))
    conn.commit()
    if cur.rowcount == 0:
        raise TaskGone(task_id)


def stop(conn, member_id: int, task_id: int) -> bool:
    """멈추기: a waiting task of the member's stops at its next step. False when there is none."""
    cur = conn.execute("UPDATE browse_tasks SET status = 'stopped', progress = NULL, finished_at = ? "
                       "WHERE id = ? AND member_id = ? AND status IN ('queued', 'running')",
                       (config.now_iso(), task_id, member_id))
    conn.commit()
    return cur.rowcount > 0


def delete(conn, member_id: int, task_id: int) -> bool:
    cur = conn.execute("DELETE FROM browse_tasks WHERE id = ? AND member_id = ?", (task_id, member_id))
    conn.commit()
    return cur.rowcount > 0


def status_of(conn, task_id: int) -> str | None:
    r = conn.execute("SELECT status FROM browse_tasks WHERE id = ?", (task_id,)).fetchone()
    return r["status"] if r else None


def recover(conn) -> int:
    """Tasks left running by a server that went down are failed (one worker runs them)."""
    cur = conn.execute("UPDATE browse_tasks SET status = 'error', error = '중간에 멈췄어요. 다시 맡겨 주세요.', "
                       "progress = NULL, finished_at = ? WHERE status = 'running'", (config.now_iso(),))
    conn.commit()
    return cur.rowcount


def claim(conn) -> dict | None:
    r = conn.execute("SELECT * FROM browse_tasks WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    if r is None:
        return None
    conn.execute("UPDATE browse_tasks SET status = 'running' WHERE id = ? AND status = 'queued'", (r["id"],))
    conn.commit()
    return _row(r)
