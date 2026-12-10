"""The profile's values in the database: a member's own (table profile) and the household's (one answer
for the whole family, table household). The fields themselves are in fields.py."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from life.core.config import now_iso
from life.core.db.util import ago as _ago, dumps as _dumps, member_of, row as _row  # noqa: F401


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


def write_values(conn, values: dict[str, Any], source: str) -> None:
    """Write the values without committing (the caller commits with what else it changes)."""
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
        write_values(conn, values, source)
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
