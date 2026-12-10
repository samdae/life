"""The chat's rows: the turns (chat_turns, in the family's database) and the questions asked about the
collected documents (asks, in the member's own file)."""

from __future__ import annotations

from life.assistant.builder import stages
from life.core.config import now_iso
from life.core.db.util import ago as _ago, dumps as _dumps, member_of, row as _row  # noqa: F401


# --- asks ------------------------------------------------------------------------------------


def _ask(row):
    return _row(row, json_cols=("answer_json",))


def create_ask(conn, question: str, *, item_id: int | None = None) -> int:
    cur = conn.execute("INSERT INTO asks (question, item_id, created_at) VALUES (?, ?, ?)",
                       (question, item_id, now_iso()))
    conn.commit()
    return cur.lastrowid


def claim_next_ask(conn) -> dict | None:
    """Atomically move the oldest queued ask to 'running' and return it."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT * FROM asks WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
        if row is None:
            conn.commit()
            return None
        conn.execute("UPDATE asks SET status='running' WHERE id=?", (row["id"],))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_ask(conn, row["id"])


def finish_ask(conn, ask_id: int, *, answer: dict | None = None, error: str | None = None) -> None:
    status = "error" if error is not None else "done"
    conn.execute(
        "UPDATE asks SET status=?, answer_json=?, error=?, finished_at=? WHERE id=?",
        (status, _dumps(answer) if answer is not None else None, error, now_iso(), ask_id))
    conn.commit()


def get_ask(conn, ask_id: int) -> dict | None:
    return _ask(conn.execute("SELECT * FROM asks WHERE id=?", (ask_id,)).fetchone())


def list_asks(conn, *, limit: int = 30) -> list[dict]:
    rows = conn.execute("SELECT * FROM asks ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [_ask(r) for r in rows]


def requeue_stale_asks(conn, *, older_than_minutes: int = 30) -> int:
    # The table has no start time, so created_at is the age reference. With 0 minutes every
    # running question is put back (timestamps have one-second resolution, hence "<=").
    cur = conn.execute("UPDATE asks SET status='queued' WHERE status='running' AND created_at<=?",
                       (_ago(minutes=older_than_minutes),))
    conn.commit()
    return cur.rowcount

# --- chat ------------------------------------------------------------------------------------


def _chat(row):
    out = _row(row, json_cols=("reply_json", "applied_json", "attachments_json"), bool_cols=("skip_wait",))
    if out is not None and out.get("attachments") is None:
        out["attachments"] = []
    return out


def create_chat_turn(conn, message: str, attachments: list[dict] | None = None, *,
                     skip_wait: bool = False, plan_turn: int | None = None) -> int:
    """A new turn. It waits for the member's earlier unfinished turns (it then sees their
    answers), unless `skip_wait`: then it is answered alongside them. `plan_turn`: the turn whose
    기획서 this one builds (no chat call; life.assistant.chat.turn.build_from_plan)."""
    from life.core.db.conn import OWNER_ID

    cur = conn.execute(
        "INSERT INTO chat_turns (message, created_at, member_id, attachments_json, skip_wait, plan_turn) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (message, now_iso(), member_of(conn) or OWNER_ID, _dumps(attachments) if attachments else None,
         1 if skip_wait else 0, plan_turn))
    conn.commit()
    return cur.lastrowid


def claim_next_chat_turn(conn) -> dict | None:
    """Atomically move the oldest queued chat turn that may start to 'running' and return it. A
    turn may start when it skips the wait or no earlier turn of its member is unfinished."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT t.id FROM chat_turns t WHERE t.status='queued' AND (t.skip_wait=1 OR NOT EXISTS ("
            "SELECT 1 FROM chat_turns p WHERE p.member_id=t.member_id AND p.id<t.id"
            " AND p.status IN ('queued','running'))) ORDER BY t.id LIMIT 1").fetchone()
        if row is None:
            conn.commit()
            return None
        conn.execute("UPDATE chat_turns SET status='running' WHERE id=?", (row["id"],))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_chat_turn(conn, row["id"])


def finish_chat_turn(conn, turn_id: int, *, reply: dict | None = None,
                     error: str | None = None) -> bool:
    """Store the answer (or the error). A turn the member stopped keeps its stop: False then."""
    status = "error" if error is not None else "done"
    cur = conn.execute(
        "UPDATE chat_turns SET status=?, reply_json=?, error=?, finished_at=? WHERE id=? AND stopped_at IS NULL",
        (status, _dumps(reply) if reply is not None else None, error, now_iso(), turn_id))
    conn.commit()
    return cur.rowcount > 0


def set_chat_progress(conn, turn_id: int, progress: str | None) -> None:
    """Where a waiting turn is. `progress_at` (where the bar starts creeping) moves only when the stage
    does, not when only the words after it change (builder stages.DETAIL)."""
    row = conn.execute("SELECT progress FROM chat_turns WHERE id=?", (turn_id,)).fetchone()
    if progress and row is not None and row[0] and stages.stage_of(row[0]) == stages.stage_of(progress):
        conn.execute("UPDATE chat_turns SET progress=? WHERE id=?", (progress, turn_id))
    else:
        conn.execute("UPDATE chat_turns SET progress=?, progress_at=? WHERE id=?", (progress, now_iso(), turn_id))
    conn.commit()


def stop_chat_turn(conn, turn_id: int) -> bool:
    """Stop a turn of the connection's member that is still waiting or running. False when it
    is not theirs or already finished."""
    member = member_of(conn)
    sql = ("UPDATE chat_turns SET status='error', error=NULL, progress=NULL, stopped_at=?, finished_at=? "
           "WHERE id=? AND status IN ('queued','running')")
    params: tuple = (now_iso(), now_iso(), turn_id)
    if member is not None:
        sql += " AND member_id=?"
        params += (member,)
    cur = conn.execute(sql, params)
    conn.commit()
    return cur.rowcount > 0


def set_chat_reply(conn, turn_id: int, reply: dict) -> None:
    conn.execute("UPDATE chat_turns SET reply_json=? WHERE id=?", (_dumps(reply), turn_id))
    conn.commit()


def get_chat_turn(conn, turn_id: int) -> dict | None:
    """A turn of the connection's member (any member's on a family connection)."""
    member = member_of(conn)
    if member is None:
        return _chat(conn.execute("SELECT * FROM chat_turns WHERE id=?", (turn_id,)).fetchone())
    return _chat(conn.execute("SELECT * FROM chat_turns WHERE id=? AND member_id=?",
                              (turn_id, member)).fetchone())


def list_chat_turns(conn, *, limit: int = 20) -> list[dict]:
    member = member_of(conn)
    if member is None:
        rows = conn.execute("SELECT * FROM chat_turns ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM chat_turns WHERE member_id=? ORDER BY id DESC LIMIT ?",
                            (member, int(limit))).fetchall()
    return [_chat(r) for r in rows]


def mark_chat_applied(conn, turn_id: int, applied: dict) -> None:
    conn.execute("UPDATE chat_turns SET applied_json=? WHERE id=?", (_dumps(applied), turn_id))
    conn.commit()


def requeue_stale_chat_turns(conn, *, older_than_minutes: int = 30) -> int:
    cur = conn.execute(
        "UPDATE chat_turns SET status='queued' WHERE status='running' AND created_at<=?",
        (_ago(minutes=older_than_minutes),))
    conn.commit()
    return cur.rowcount
