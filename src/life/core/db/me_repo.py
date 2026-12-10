"""Repository functions for me.db. See docs/IMPLEMENTATION.md section 4.4."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from life.core.config import now_iso


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _row(row: sqlite3.Row | None, *, json_cols: Sequence[str] = (),
         bool_cols: Sequence[str] = ()) -> dict | None:
    if row is None:
        return None
    out: dict[str, Any] = {}
    for key in row.keys():
        value = row[key]
        if key in json_cols:
            out[key[: -len("_json")]] = json.loads(value) if value is not None else None
        elif key in bool_cols:
            out[key] = bool(value)
        else:
            out[key] = value
    return out


def _ago(**delta) -> str:
    moment = datetime.now(timezone.utc) - timedelta(**delta)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- profile ---------------------------------------------------------------------------------


def member_of(conn) -> int | None:
    """The member a connection belongs to (life.core.db.conn.connect_member), None for the family's."""
    return getattr(conn, "member_id", None)


def get_profile(conn) -> dict[str, Any]:
    """The member's own values and the household's (one answer for the whole family)."""
    out = {r["key"]: json.loads(r["value_json"])
           for r in conn.execute("SELECT key, value_json FROM profile").fetchall()}
    for r in conn.execute("SELECT key, value_json FROM household").fetchall():
        out[r["key"]] = json.loads(r["value_json"])
    return dict(sorted(out.items()))


def profile_hash(conn) -> str:
    text = json.dumps(get_profile(conn), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_profile(conn, values: dict[str, Any], source: str) -> None:
    from life.core.profile.fields import HOUSEHOLD_KEYS

    now = now_iso()
    for key, value in values.items():
        if key in HOUSEHOLD_KEYS:
            conn.execute("DELETE FROM profile WHERE key=?", (key,))  # one place only
            if value is None:
                conn.execute("DELETE FROM household WHERE key=?", (key,))
            else:
                conn.execute(
                    """INSERT INTO household (key, value_json, source, updated_at, updated_by)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,
                         source=excluded.source, updated_at=excluded.updated_at,
                         updated_by=excluded.updated_by""",
                    (key, _dumps(value), source, now, member_of(conn)))
        elif value is None:
            conn.execute("DELETE FROM profile WHERE key=?", (key,))
        else:
            conn.execute(
                """INSERT INTO profile (key, value_json, source, updated_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,
                     source=excluded.source, updated_at=excluded.updated_at""",
                (key, _dumps(value), source, now))


def set_profile_values(conn, values: dict[str, Any], *, source: str = "user") -> str:
    """Write validated values (None deletes the key). An open question asking for one of the
    keys is closed as answered with the new value: the form or the chat answered it."""
    try:
        _write_profile(conn, values, source)
        now = now_iso()
        for key, value in values.items():
            if value is not None:
                conn.execute(
                    "UPDATE questions SET status='answered', answer_json=?, answered_at=?"
                    " WHERE field_key=? AND status='open'", (_dumps(value), now, key))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return profile_hash(conn)


# --- questions -------------------------------------------------------------------------------


def _question(row):
    return _row(row, json_cols=("answer_json",))


def open_question(conn, *, text: str, field_key: str | None = None, why: str | None = None,
                  item_id: int | None = None) -> int | None:
    if field_key is not None:
        if field_key in get_profile(conn):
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
            _write_profile(conn, {q["field_key"]: answer}, "question")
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


# --- push ------------------------------------------------------------------------------------


def upsert_subscription(conn, *, endpoint: str, p256dh: str, auth: str,
                        user_agent: str | None = None) -> int:
    """A device's subscription, for the member of the connection (a phone that changes hands
    moves to the member who subscribed last)."""
    from life.core.db.conn import OWNER_ID

    conn.execute(
        """INSERT INTO push_subscriptions (endpoint, p256dh, auth, user_agent, created_at, member_id)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(endpoint) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth,
             user_agent=excluded.user_agent, fail_count=0, member_id=excluded.member_id""",
        (endpoint, p256dh, auth, user_agent, now_iso(), member_of(conn) or OWNER_ID))
    conn.commit()
    return conn.execute("SELECT id FROM push_subscriptions WHERE endpoint=?",
                        (endpoint,)).fetchone()[0]


def list_subscriptions(conn) -> list[dict]:
    """The member's devices; every device on a family connection."""
    member = member_of(conn)
    if member is None:
        rows = conn.execute("SELECT * FROM push_subscriptions ORDER BY id").fetchall()
    else:
        rows = conn.execute("SELECT * FROM push_subscriptions WHERE member_id=? ORDER BY id",
                            (member,)).fetchall()
    return [_row(r) for r in rows]


def delete_subscription(conn, endpoint: str) -> None:
    conn.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (endpoint,))
    conn.commit()


def mark_subscription_result(conn, endpoint: str, *, ok: bool) -> None:
    if ok:
        conn.execute("UPDATE push_subscriptions SET last_ok_at=?, fail_count=0 WHERE endpoint=?",
                     (now_iso(), endpoint))
    else:
        conn.execute("UPDATE push_subscriptions SET fail_count=fail_count+1 WHERE endpoint=?",
                     (endpoint,))
    conn.commit()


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
    기획서 this one builds (no chat call; life.assistant.chat.chat)."""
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


# --- apps ------------------------------------------------------------------------------------


def _app(row):
    out = _row(row, json_cols=("spec_json", "prev_spec_json", "summary_json"),
               bool_cols=("remind", "shared"))
    if out is not None:
        from life.tools.appkit.spec import upgrade_spec  # pure code; imported here to keep the repo light

        out["spec"] = upgrade_spec(out["spec"])
        out["prev_spec"] = upgrade_spec(out["prev_spec"])
    return out


def _seen_by(conn) -> tuple[str, tuple]:
    """The SQL condition (and its parameters) for the apps the connection's member may see: the
    shared ones and their own. Nothing is hidden on a family connection."""
    member = member_of(conn)
    if member is None:
        return "1=1", ()
    return "(shared=1 OR owner_id=?)", (member,)


def create_app(conn, spec: dict, screen: str | None = None, *, shared: bool = False) -> int:
    """A new app owned by the connection's member, shared with the family or theirs alone."""
    from life.core.db.conn import OWNER_ID

    now = now_iso()
    cur = conn.execute(
        """INSERT INTO apps (name, icon, spec_json, screen_html, created_at, updated_at, owner_id, shared)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (spec["name"], spec.get("icon") or "", _dumps(spec), screen, now, now,
         member_of(conn) or OWNER_ID, 1 if shared else 0))
    conn.commit()
    return cur.lastrowid


def set_app_shared(conn, app_id: int, shared: bool) -> None:
    conn.execute("UPDATE apps SET shared=?, updated_at=? WHERE id=?", (1 if shared else 0, now_iso(), app_id))
    conn.commit()


def update_app(conn, app_id: int, spec: dict, screen: str | None) -> None:
    """Replace the spec and the screen; the old pair is kept for one undo. A None screen keeps
    the screen there is (a change of the spec alone)."""
    conn.execute(
        """UPDATE apps SET prev_spec_json=spec_json, prev_screen_html=screen_html, spec_json=?,
                  screen_html=COALESCE(?, screen_html), name=?, icon=?, updated_at=? WHERE id=?""",
        (_dumps(spec), screen, spec["name"], spec.get("icon") or "", now_iso(), app_id))
    conn.commit()


def update_app_spec(conn, app_id: int, spec: dict) -> None:
    """Replace the spec only (the screen stays); the old pair is kept for one undo."""
    update_app(conn, app_id, spec, None)


def undo_app_spec(conn, app_id: int) -> bool:
    """Swap the spec and screen with the ones before them."""
    row = conn.execute("SELECT spec_json, prev_spec_json, screen_html, prev_screen_html FROM apps WHERE id=?",
                       (app_id,)).fetchone()
    if row is None or row["prev_spec_json"] is None:
        return False
    prev = json.loads(row["prev_spec_json"])
    conn.execute(
        """UPDATE apps SET spec_json=?, prev_spec_json=?, screen_html=?, prev_screen_html=?, name=?, icon=?,
                  updated_at=? WHERE id=?""",
        (row["prev_spec_json"], row["spec_json"], row["prev_screen_html"], row["screen_html"],
         prev["name"], prev.get("icon") or "", now_iso(), app_id))
    conn.commit()
    return True


def set_app_status(conn, app_id: int, status: str) -> None:
    if status not in ("active", "archived"):
        raise ValueError(f"unknown app status: {status}")
    conn.execute("UPDATE apps SET status=?, updated_at=? WHERE id=?", (status, now_iso(), app_id))
    conn.commit()


def finish_app(conn, app_id: int, summary: dict) -> None:
    """End a project: keep its summary and archive it."""
    now = now_iso()
    conn.execute("UPDATE apps SET status='archived', finished_at=?, summary_json=?, updated_at=? WHERE id=?",
                 (now, _dumps(summary), now, app_id))
    conn.commit()


def set_app_remind(conn, app_id: int, on: bool) -> None:
    conn.execute("UPDATE apps SET remind=?, updated_at=? WHERE id=?", (1 if on else 0, now_iso(), app_id))
    conn.commit()


def delete_app(conn, app_id: int) -> int:
    """Delete an app: it leaves the home, the archive and its pages, but it stays archived with
    its records, which the chat can still look up (and settings can restore or purge). Returns
    how many records it keeps."""
    now = now_iso()
    conn.execute("UPDATE apps SET status='archived', deleted_at=?, updated_at=? WHERE id=?", (now, now, app_id))
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM app_records WHERE app_id=?", (app_id,)).fetchone()[0]


def restore_deleted_app(conn, app_id: int) -> None:
    """Bring a deleted app back to the archive."""
    conn.execute("UPDATE apps SET deleted_at=NULL, updated_at=? WHERE id=?", (now_iso(), app_id))
    conn.commit()


def purge_app(conn, app_id: int) -> int:
    """Remove an app and all its records for good. Returns how many records went with it."""
    n = conn.execute("DELETE FROM app_records WHERE app_id=?", (app_id,)).rowcount
    conn.execute("DELETE FROM apps WHERE id=?", (app_id,))
    conn.commit()
    return n


def _deleted_sql(deleted: bool | None) -> str:
    if deleted is None:
        return "1=1"
    return "deleted_at IS NOT NULL" if deleted else "deleted_at IS NULL"


def get_app(conn, app_id: int, *, deleted: bool | None = False) -> dict | None:
    """The app, or None when it does not exist or the connection's member may not see it. A
    deleted app only with deleted=True (or None: whichever it is)."""
    seen, params = _seen_by(conn)
    return _app(conn.execute(f"SELECT * FROM apps WHERE id=? AND {seen} AND {_deleted_sql(deleted)}",
                             (app_id, *params)).fetchone())


def list_apps(conn, *, status: str | None = "active", deleted: bool | None = False) -> list[dict]:
    """The apps the connection's member sees, of one status (None: any). Deleted apps only with
    deleted=True (only them) or deleted=None (them too)."""
    seen, params = _seen_by(conn)
    where = f"{seen} AND {_deleted_sql(deleted)}"
    if status is None:
        rows = conn.execute(f"SELECT * FROM apps WHERE {where} ORDER BY id", params).fetchall()
    else:
        rows = conn.execute(f"SELECT * FROM apps WHERE status=? AND {where} ORDER BY id",
                            (status, *params)).fetchall()
    return [_app(r) for r in rows]


def _record(row):
    return _row(row, json_cols=("values_json",))


def add_record(conn, app_id: int, values: dict, collection: str = "main") -> int:
    now = now_iso()
    cur = conn.execute(
        """INSERT INTO app_records (app_id, collection, values_json, created_at, updated_at, member_id)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (app_id, collection, _dumps(values), now, now, member_of(conn)))
    conn.commit()
    return cur.lastrowid


def update_record(conn, record_id: int, values: dict) -> None:
    conn.execute("UPDATE app_records SET values_json=?, updated_at=? WHERE id=?",
                 (_dumps(values), now_iso(), record_id))
    conn.commit()


def delete_record(conn, record_id: int) -> None:
    conn.execute("DELETE FROM app_records WHERE id=?", (record_id,))
    conn.commit()


def get_record(conn, record_id: int) -> dict | None:
    return _record(conn.execute("SELECT * FROM app_records WHERE id=?", (record_id,)).fetchone())


def list_records(conn, app_id: int, collection: str | None = None) -> list[dict]:
    """Records of an app, newest first; of one collection when it is given."""
    if collection is None:
        rows = conn.execute("SELECT * FROM app_records WHERE app_id=? ORDER BY id DESC", (app_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM app_records WHERE app_id=? AND collection=? ORDER BY id DESC",
                            (app_id, collection)).fetchall()
    return [_record(r) for r in rows]


# --- runs ------------------------------------------------------------------------------------


def _pid_alive(pid: int) -> bool:
    """Whether a process with this id exists. Never signals it: on Windows os.kill would end it."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p  # a handle is pointer-sized
        kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
        kernel32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists, it is just not ours
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:  # pragma: no cover - the app runs on Windows
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_run(conn, job: str) -> int:
    # The process id lets has_running_run tell a run that is going from one that died.
    cur = conn.execute(
        "INSERT INTO runs (job, status, started_at, stats_json) VALUES (?, 'running', ?, ?)",
        (job, now_iso(), _dumps({"pid": os.getpid()})))
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id: int, *, status: str, stats: dict | None = None,
               error: str | None = None) -> None:
    conn.execute("UPDATE runs SET status=?, finished_at=?, stats_json=?, error=? WHERE id=?",
                 (status, now_iso(), _dumps(stats or {}), error, run_id))
    conn.commit()


def list_runs(conn, *, limit: int = 20) -> list[dict]:
    rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [_row(r, json_cols=("stats_json",)) for r in rows]


def has_running_run(conn, job: str, *, max_age_hours: int = 6) -> bool:
    rows = conn.execute(
        "SELECT id, stats_json FROM runs WHERE job=? AND status='running' AND started_at>=?"
        " ORDER BY id", (job, _ago(hours=max_age_hours))).fetchall()
    for row in rows:
        try:
            pid = json.loads(row["stats_json"] or "{}").get("pid")
        except ValueError:
            pid = None
        if isinstance(pid, int) and not _pid_alive(pid):
            # The process that owned this run is gone (killed, crashed, the PC went down).
            conn.execute("UPDATE runs SET status='error', finished_at=?, error=? WHERE id=?",
                         (now_iso(), "실행이 중간에 끊겼습니다.", row["id"]))
            conn.commit()
            continue
        return True
    return False


# --- kv --------------------------------------------------------------------------------------


def kv_get(conn, k: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def kv_set(conn, k: str, v: str) -> None:
    conn.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                 (k, v))
    conn.commit()


def kv_delete(conn, k: str) -> None:
    conn.execute("DELETE FROM kv WHERE k=?", (k,))
    conn.commit()


# --- app code runs (docs/APP_CONTAINER.md 4.3) ---------------------------------------------------------


def start_job_run(conn, app_id: int, job_key: str, member_id: int, *, manual: bool = False) -> int:
    cur = conn.execute("INSERT INTO job_runs (app_id, job_key, member_id, manual, started_at) VALUES (?, ?, ?, ?, ?)",
                       (app_id, job_key, member_id, 1 if manual else 0, now_iso()))
    conn.commit()
    return cur.lastrowid


def finish_job_run(conn, run_id: int, *, ok: bool, error: str | None, log_tail: str, result: Any) -> None:
    conn.execute("UPDATE job_runs SET finished_at=?, ok=?, error=?, log_tail=?, result_json=? WHERE id=?",
                 (now_iso(), 1 if ok else 0, error, log_tail, _dumps(result) if result is not None else None, run_id))
    conn.commit()


def list_job_runs(conn, app_id: int, job_key: str | None = None, *, limit: int = 10) -> list[dict]:
    if job_key is None:
        rows = conn.execute("SELECT * FROM job_runs WHERE app_id=? ORDER BY id DESC LIMIT ?", (app_id, limit))
    else:
        rows = conn.execute("SELECT * FROM job_runs WHERE app_id=? AND job_key=? ORDER BY id DESC LIMIT ?",
                            (app_id, job_key, limit))
    return [_row(r, json_cols=("result_json",)) for r in rows.fetchall()]
