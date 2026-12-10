"""policy.db, the catalog entries: every service of a catalog source (정부24) as it was listed, whether it is
still listed, and the item made of it.

docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

from life.core.config import now_iso
from life.core.db.util import dumps as _dumps, row as _row


def _entry(row):
    return _row(row, json_cols=("fields_json", "conds_json"))


def sync_catalog_entries(conn, source_id: int, rows: list[dict]) -> dict:
    """Store one full listing of a catalog source.

    Each row: ext_id, title, agency, agency_type, agency_code, user_kinds, views, fields, conds,
    content_hash. New ids are inserted, known ids refreshed (changed_at moves only when the hash
    changes, and gone_at is cleared), and active ids missing from `rows` get gone_at.
    Returns {"new", "changed", "unchanged", "gone"}.
    """
    now = now_iso()
    stats = {"new": 0, "changed": 0, "unchanged": 0, "gone": 0}
    known = {r["ext_id"]: (r["id"], r["content_hash"]) for r in conn.execute(
        "SELECT id, ext_id, content_hash FROM catalog_entries WHERE source_id=?", (source_id,))}
    seen: set[str] = set()
    try:
        for row in rows:
            ext_id = str(row["ext_id"])
            if ext_id in seen:
                continue
            seen.add(ext_id)
            values = (row["title"], row.get("agency"), row.get("agency_type"), row.get("agency_code"),
                      row.get("user_kinds"), int(row.get("views") or 0), _dumps(row["fields"]),
                      _dumps(row.get("conds") or {}), row["content_hash"])
            if ext_id not in known:
                conn.execute(
                    """INSERT INTO catalog_entries (title, agency, agency_type, agency_code, user_kinds,
                       views, fields_json, conds_json, content_hash, source_id, ext_id, first_seen_at,
                       last_seen_at, changed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (*values, source_id, ext_id, now, now, now))
                stats["new"] += 1
                continue
            entry_id, old_hash = known[ext_id]
            changed = old_hash != row["content_hash"]
            conn.execute(
                """UPDATE catalog_entries SET title=?, agency=?, agency_type=?, agency_code=?,
                   user_kinds=?, views=?, fields_json=?, conds_json=?, content_hash=?,
                   last_seen_at=?, gone_at=NULL, changed_at=CASE WHEN ? THEN ? ELSE changed_at END
                   WHERE id=?""",
                (*values, now, int(changed), now, entry_id))
            stats["changed" if changed else "unchanged"] += 1
        for ext_id, (entry_id, _) in known.items():
            if ext_id in seen:
                continue
            cur = conn.execute("UPDATE catalog_entries SET gone_at=? WHERE id=? AND gone_at IS NULL",
                               (now, entry_id))
            stats["gone"] += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return stats


def count_catalog_entries(conn, source_id: int | None = None, *, active_only: bool = True) -> int:
    sql, params = "SELECT COUNT(*) FROM catalog_entries WHERE 1=1", []
    if source_id is not None:
        sql += " AND source_id=?"
        params.append(source_id)
    if active_only:
        sql += " AND gone_at IS NULL"
    return conn.execute(sql, params).fetchone()[0]


def list_catalog_entries(conn, *, active_only: bool = True, with_item: bool | None = None) -> list[dict]:
    sql, params = "SELECT * FROM catalog_entries WHERE 1=1", []
    if active_only:
        sql += " AND gone_at IS NULL"
    if with_item is True:
        sql += " AND item_id IS NOT NULL"
    elif with_item is False:
        sql += " AND item_id IS NULL"
    rows = conn.execute(sql + " ORDER BY id", params).fetchall()
    return [_entry(r) for r in rows]


def gone_catalog_entries_with_items(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM catalog_entries WHERE gone_at IS NOT NULL AND item_id IS NOT NULL ORDER BY id"
    ).fetchall()
    return [_entry(r) for r in rows]


def get_catalog_entry_for_item(conn, item_id: int) -> dict | None:
    return _entry(conn.execute("SELECT * FROM catalog_entries WHERE item_id=?", (item_id,)).fetchone())


def link_catalog_item(conn, entry_id: int, item_id: int, item_hash: str) -> None:
    conn.execute("UPDATE catalog_entries SET item_id=?, item_hash=? WHERE id=?", (item_id, item_hash, entry_id))
    conn.commit()
