"""Small helpers every repo shares: JSON columns, rows as dicts, whose connection it is."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def row(row: sqlite3.Row | None, *, json_cols: Sequence[str] = (),
        bool_cols: Sequence[str] = ()) -> dict | None:
    """A row as a dict: `x_json` columns parsed into `x`, the bool columns as bool."""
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


def limit_sql(limit: int | None) -> tuple[str, list]:
    """(" LIMIT ?", [n]) to put at the end of a query and its parameters; nothing for no limit."""
    if limit is None:
        return "", []
    return " LIMIT ?", [int(limit)]


def ago(**delta) -> str:
    moment = datetime.now(timezone.utc) - timedelta(**delta)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def member_of(conn) -> int | None:
    """The member a connection belongs to (life.core.db.conn.connect_member), None for the family's."""
    return getattr(conn, "member_id", None)
