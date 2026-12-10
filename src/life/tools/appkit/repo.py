"""The apps a member made and their records (tables apps, app_records), and the runs of an app's server
code (job_runs). All in the family's database; a member sees the shared apps and their own.

docs/impl/22-tools-appkit.md "Data"."""

from __future__ import annotations

import json
from typing import Any

from life.core.config import now_iso
from life.core.db.util import ago as _ago, dumps as _dumps, member_of, row as _row  # noqa: F401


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


KV_LAST_ID = "apps_last_id"  # the family's kv: the highest id of an app that was removed for good


def _family_kv(conn) -> str:
    """The family's kv table as this connection names it (a member's connection has a kv of its own)."""
    return "kv" if member_of(conn) is None else "family.kv"


def create_app(conn, spec: dict, screen: str | None = None, *, shared: bool = False) -> int:
    """A new app owned by the connection's member, shared with the family or theirs alone.

    Its id is one no app ever had: apps.id is a plain rowid, which SQLite would give again once the
    newest app is removed for good, and a chat turn, a push or a link that names the old app must not
    reach a new one. So the id is counted on from the highest there is or was (purge_app notes the
    ids that went). Whatever is still under the id goes first all the same (an id used before this
    rule): runs of code here, the folder and account values in life.tools.appkit.code.remove_all."""
    from life.core.db.conn import OWNER_ID
    from life.tools.appkit.code import remove_all  # files only; imported here to keep the repo light

    now = now_iso()
    cur = conn.execute(
        f"""INSERT INTO apps (id, name, icon, spec_json, screen_html, created_at, updated_at, owner_id, shared)
            VALUES (MAX((SELECT COALESCE(MAX(id), 0) FROM apps),
                        (SELECT COALESCE(MAX(CAST(v AS INTEGER)), 0) FROM {_family_kv(conn)} WHERE k=?)) + 1,
                    ?, ?, ?, ?, ?, ?, ?, ?)""",
        (KV_LAST_ID, spec["name"], spec.get("icon") or "", _dumps(spec), screen, now, now,
         member_of(conn) or OWNER_ID, 1 if shared else 0))
    app_id = cur.lastrowid
    conn.execute("DELETE FROM job_runs WHERE app_id=?", (app_id,))
    conn.commit()
    remove_all(app_id)
    return app_id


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
    return count_records(conn, app_id)


def restore_deleted_app(conn, app_id: int) -> None:
    """Bring a deleted app back to the archive."""
    conn.execute("UPDATE apps SET deleted_at=NULL, updated_at=? WHERE id=?", (now_iso(), app_id))
    conn.commit()


def purge_app(conn, app_id: int) -> int:
    """Remove an app for good from the database: the app, all its records and the runs of its code, at
    once. Returns how many records went with it. What the app keeps in files (its code, its accounts)
    goes with life.tools.appkit.code.remove_all; the action app.purge does both."""
    n = conn.execute("DELETE FROM app_records WHERE app_id=?", (app_id,)).rowcount
    conn.execute("DELETE FROM job_runs WHERE app_id=?", (app_id,))
    conn.execute("DELETE FROM apps WHERE id=?", (app_id,))
    kv = _family_kv(conn)  # the id is never given again (create_app)
    last = conn.execute(f"SELECT v FROM {kv} WHERE k=?", (KV_LAST_ID,)).fetchone()
    if last is None or int(last[0]) < app_id:
        conn.execute(f"INSERT INTO {kv} (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                     (KV_LAST_ID, str(int(app_id))))
    conn.commit()
    return n


def app_ids(conn) -> set[int]:
    """The id of every app there is, whoever sees it and whatever its state."""
    return {row[0] for row in conn.execute("SELECT id FROM apps")}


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


def count_records(conn, app_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM app_records WHERE app_id=?", (app_id,)).fetchone()[0]


# --- app code runs (docs/impl/22-tools-appkit.md "Server code") ----------------------------------------


def start_job_run(conn, app_id: int, job_key: str, member_id: int, *, manual: bool = False) -> int | None:
    """Note that a run starts. None, keeping nothing, when the app is no longer there (it was removed for
    good after the caller read it): no run is left behind for an app that does not exist."""
    cur = conn.execute(
        """INSERT INTO job_runs (app_id, job_key, member_id, manual, started_at)
           SELECT ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM apps WHERE id=?)""",
        (app_id, job_key, member_id, 1 if manual else 0, now_iso(), app_id))
    conn.commit()
    return cur.lastrowid if cur.rowcount == 1 else None


def finish_job_run(conn, run_id: int, *, ok: bool, error: str | None, log_tail: str, result: Any) -> None:
    conn.execute("UPDATE job_runs SET finished_at=?, ok=?, error=?, log_tail=?, result_json=? WHERE id=?",
                 (now_iso(), 1 if ok else 0, error, log_tail, _dumps(result) if result is not None else None, run_id))
    conn.commit()


def end_unfinished_runs(conn, error: str) -> int:
    """End every run that has no end (a life that stopped while they ran left them): failed, with `error`.
    How many."""
    cur = conn.execute("UPDATE job_runs SET finished_at=?, ok=0, error=? WHERE finished_at IS NULL", (now_iso(), error))
    conn.commit()
    return cur.rowcount


def list_job_runs(conn, app_id: int, job_key: str | None = None, *, limit: int = 10) -> list[dict]:
    if job_key is None:
        rows = conn.execute("SELECT * FROM job_runs WHERE app_id=? ORDER BY id DESC LIMIT ?", (app_id, limit))
    else:
        rows = conn.execute("SELECT * FROM job_runs WHERE app_id=? AND job_key=? ORDER BY id DESC LIMIT ?",
                            (app_id, job_key, limit))
    return [_row(r, json_cols=("result_json",)) for r in rows.fetchall()]
