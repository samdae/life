"""A member's side of the benefits: the questions the judging asks, the POINT, verdicts (matches), the
quick review (triage), what the member marked on an item (item states) and the daily briefings.
All in the member's own database file.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

from typing import Any, Sequence

from life.core.config import now_iso
from life.core.db.util import ago as _ago, dumps as _dumps, member_of, row as _row  # noqa: F401
from life.core.profile import repo as profile_repo


# --- questions -------------------------------------------------------------------------------


def _question(row):
    return _row(row, json_cols=("answer_json",))


def open_question(conn, *, text: str, field_key: str | None = None, why: str | None = None,
                  item_id: int | None = None) -> int | None:
    if field_key is not None:
        if field_key in profile_repo.get_profile(conn):
            return None
        if conn.execute("SELECT 1 FROM questions WHERE field_key=? AND status IN ('open','dismissed')",
                        (field_key,)).fetchone():
            return None
    else:
        if conn.execute("SELECT 1 FROM questions WHERE text=?", (text,)).fetchone():
            return None
        if item_id is not None and conn.execute(
                "SELECT 1 FROM questions WHERE item_id=? AND field_key IS NULL"
                " AND status='dismissed'", (item_id,)).fetchone():
            return None
    cur = conn.execute(
        "INSERT INTO questions (field_key, text, why, item_id, created_at) VALUES (?, ?, ?, ?, ?)",
        (field_key, text, why, item_id, now_iso()))
    conn.commit()
    return cur.lastrowid


def list_questions(conn, *, status: str | None = "open") -> list[dict]:
    sql, params = "SELECT * FROM questions", []
    if status is not None:
        sql += " WHERE status=?"
        params.append(status)
    sql += " ORDER BY id DESC"
    return [_question(r) for r in conn.execute(sql, params).fetchall()]


def get_question(conn, question_id: int) -> dict | None:
    return _question(conn.execute("SELECT * FROM questions WHERE id=?", (question_id,)).fetchone())


def answer_question(conn, question_id: int, answer: Any) -> None:
    q = get_question(conn, question_id)
    if q is None:
        raise KeyError(f"no question with id {question_id}")
    try:
        conn.execute(
            "UPDATE questions SET status='answered', answer_json=?, answered_at=? WHERE id=?",
            (_dumps(answer), now_iso(), question_id))
        if q["field_key"] is not None:
            profile_repo.write_values(conn, {q["field_key"]: answer}, "question")
        elif q["item_id"] is not None:
            conn.execute("DELETE FROM matches WHERE item_id=?", (q["item_id"],))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def delete_question(conn, question_id: int) -> None:
    """Take back a question that is still open (nothing asks it any more)."""
    conn.execute("DELETE FROM questions WHERE id=? AND status='open'", (question_id,))
    conn.commit()


def dismiss_question(conn, question_id: int) -> None:
    conn.execute("UPDATE questions SET status='dismissed', answered_at=? WHERE id=?",
                 (now_iso(), question_id))
    conn.commit()

# --- points ----------------------------------------------------------------------------------


def get_point(conn, profile_hash: str) -> str | None:
    row = conn.execute("SELECT content_md FROM points WHERE profile_hash=?",
                       (profile_hash,)).fetchone()
    return row[0] if row else None


def save_point(conn, profile_hash: str, content_md: str) -> None:
    conn.execute(
        """INSERT INTO points (profile_hash, content_md, created_at) VALUES (?, ?, ?)
           ON CONFLICT(profile_hash) DO UPDATE SET content_md=excluded.content_md,
             created_at=excluded.created_at""",
        (profile_hash, content_md, now_iso()))
    conn.commit()

# --- matches ---------------------------------------------------------------------------------

_MATCH_JSON = ("deps_json", "todo_json", "missing_json", "tags_json")


def _match(row):
    return _row(row, json_cols=_MATCH_JSON, bool_cols=("unverified",))


def get_match(conn, item_id: int, item_version: int) -> dict | None:
    return _match(conn.execute("SELECT * FROM matches WHERE item_id=? AND item_version=?",
                               (item_id, item_version)).fetchone())


def latest_match_for_item(conn, item_id: int) -> dict | None:
    """The verdict on the newest judged version of the item."""
    return _match(conn.execute(
        "SELECT * FROM matches WHERE item_id=? ORDER BY item_version DESC LIMIT 1",
        (item_id,)).fetchone())


def save_match(conn, *, item_id: int, item_version: int, profile_hash: str, verdict: str,
               stage: str, why: str, deps: dict | None = None, headline: str | None = None,
               todo: list | None = None, missing: list | None = None, importance: int = 2,
               unverified: bool = False) -> int:
    conn.execute(
        """INSERT INTO matches (item_id, item_version, profile_hash, deps_json, verdict, stage,
             headline, why, todo_json, missing_json, importance, unverified, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(item_id, item_version) DO UPDATE SET
             profile_hash=excluded.profile_hash, deps_json=excluded.deps_json,
             verdict=excluded.verdict, stage=excluded.stage, headline=excluded.headline,
             why=excluded.why, todo_json=excluded.todo_json, missing_json=excluded.missing_json,
             importance=excluded.importance, unverified=excluded.unverified,
             created_at=excluded.created_at, tags_json=NULL""",
        (item_id, item_version, profile_hash, _dumps(deps or {}), verdict, stage, headline, why,
         _dumps(todo or []), _dumps(missing or []), importance, int(unverified), now_iso()))
    conn.commit()
    return conn.execute("SELECT id FROM matches WHERE item_id=? AND item_version=?",
                        (item_id, item_version)).fetchone()[0]


def set_match_tags(conn, match_id: int, tags: dict) -> None:
    """Grade facts and use pattern of a shown verdict (pipeline/classify.py)."""
    conn.execute("UPDATE matches SET tags_json=? WHERE id=?", (_dumps(tags), match_id))
    conn.commit()


def list_matches(conn, *, verdicts: Sequence[str] | None = None,
                 since: str | None = None) -> list[dict]:
    where, params = [], []
    if verdicts is not None:
        verdicts = list(verdicts)
        if not verdicts:
            return []
        where.append("verdict IN (%s)" % ",".join("?" * len(verdicts)))
        params.extend(verdicts)
    if since is not None:
        where.append("created_at >= ?")
        params.append(since)
    sql = "SELECT * FROM matches"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    return [_match(r) for r in conn.execute(sql, params).fetchall()]


def delete_matches_for_item(conn, item_id: int) -> int:
    cur = conn.execute("DELETE FROM matches WHERE item_id=?", (item_id,))
    conn.commit()
    return cur.rowcount

# --- triage ----------------------------------------------------------------------------------


def get_triage(conn, item_id: int, item_version: int) -> dict | None:
    return _row(conn.execute("SELECT * FROM triage WHERE item_id=? AND item_version=?",
                             (item_id, item_version)).fetchone(),
                json_cols=("deps_json",), bool_cols=("keep",))


def save_triage(conn, *, item_id: int, item_version: int, keep: bool, why: str, deps: dict) -> None:
    conn.execute(
        """INSERT INTO triage (item_id, item_version, keep, why, deps_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(item_id, item_version) DO UPDATE SET keep=excluded.keep, why=excluded.why,
             deps_json=excluded.deps_json, created_at=excluded.created_at""",
        (item_id, item_version, int(keep), why, _dumps(deps), now_iso()))
    conn.commit()

# --- item states -----------------------------------------------------------------------------


def set_item_state(conn, item_id: int, state: str | None, *, snooze_until: str | None = None,
                   until_day: str | None = None) -> None:
    """state: 'done' | 'ignored' | 'later' | 'using', or None to clear. snooze_until is for
    'later'; until_day is the last day of use for 'using' and the day a 'done' item comes back."""
    if state is None:
        conn.execute("DELETE FROM item_states WHERE item_id=?", (item_id,))
    else:
        conn.execute(
            """INSERT INTO item_states (item_id, state, snooze_until, until_day, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(item_id) DO UPDATE SET state=excluded.state,
                 snooze_until=excluded.snooze_until, until_day=excluded.until_day,
                 updated_at=excluded.updated_at""",
            (item_id, state, snooze_until, until_day, now_iso()))
    member = member_of(conn)
    if member is not None:  # the others see that this member took care of it (DESIGN 4 "가족")
        if state in ("done", "using"):
            conn.execute(
                """INSERT INTO item_marks (member_id, item_id, state, updated_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(member_id, item_id) DO UPDATE SET state=excluded.state,
                     updated_at=excluded.updated_at""", (member, item_id, state, now_iso()))
        else:
            conn.execute("DELETE FROM item_marks WHERE member_id=? AND item_id=?", (member, item_id))
    conn.commit()


def get_item_states(conn) -> dict[int, dict]:
    return {r["item_id"]: _row(r) for r in conn.execute("SELECT * FROM item_states").fetchall()}


def state_hides(state: dict | None, day: str) -> bool:
    """Whether the owner's own mark keeps the item out of the briefing sections on `day`
    (YYYY-MM-DD). A benefit in use lives in the wallet instead; a 'done' item with an
    until_day (a yearly step) comes back on that day; 'later' until its snooze_until."""
    if not state:
        return False
    kind = state["state"]
    if kind in ("ignored", "using"):
        return True
    if kind == "done":
        return not state.get("until_day") or state["until_day"] > day
    return kind == "later" and bool(state.get("snooze_until")) and state["snooze_until"] > day

# --- briefings -------------------------------------------------------------------------------


def _briefing(row):
    return _row(row, json_cols=("body_json",))


def save_briefing(conn, *, day: str, kind: str, title: str, body: dict, entry_count: int,
                  notify_count: int) -> int:
    conn.execute(
        """INSERT INTO briefings (day, kind, title, body_json, entry_count, notify_count, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(day, kind) DO UPDATE SET title=excluded.title, body_json=excluded.body_json,
             entry_count=excluded.entry_count, notify_count=excluded.notify_count,
             created_at=excluded.created_at""",
        (day, kind, title, _dumps(body), entry_count, notify_count, now_iso()))
    conn.commit()
    return conn.execute("SELECT id FROM briefings WHERE day=? AND kind=?", (day, kind)).fetchone()[0]


def get_briefing(conn, *, day: str | None = None, kind: str = "daily") -> dict | None:
    if day is None:
        row = conn.execute("SELECT * FROM briefings WHERE kind=? ORDER BY day DESC, id DESC LIMIT 1",
                           (kind,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM briefings WHERE day=? AND kind=?", (day, kind)).fetchone()
    return _briefing(row)


def get_briefing_by_id(conn, briefing_id: int) -> dict | None:
    return _briefing(conn.execute("SELECT * FROM briefings WHERE id=?", (briefing_id,)).fetchone())


def previous_briefing(conn, *, before_day: str, kind: str = "daily") -> dict | None:
    return _briefing(conn.execute(
        "SELECT * FROM briefings WHERE kind=? AND day<? ORDER BY day DESC, id DESC LIMIT 1",
        (kind, before_day)).fetchone())


def list_briefings(conn, *, limit: int = 30) -> list[dict]:
    rows = conn.execute("SELECT * FROM briefings ORDER BY day DESC, id DESC LIMIT ?",
                        (int(limit),)).fetchall()
    return [_briefing(r) for r in rows]


def mark_briefing_pushed(conn, briefing_id: int) -> None:
    conn.execute("UPDATE briefings SET pushed_at=? WHERE id=?", (now_iso(), briefing_id))
    conn.commit()
