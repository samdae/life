"""Small named values (table kv): a member's settings on a member connection, the family's on the family's."""

from __future__ import annotations


# --- kv --------------------------------------------------------------------------------------


def get(conn, k: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def set(conn, k: str, v: str) -> None:
    conn.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                 (k, v))
    conn.commit()


def delete(conn, k: str) -> None:
    conn.execute("DELETE FROM kv WHERE k=?", (k,))
    conn.commit()
