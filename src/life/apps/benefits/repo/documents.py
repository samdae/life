"""policy.db, what was collected: the sources, the documents read from them, a document's sections, and the
lines of text already read (so a line that comes again is not read twice).

docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

from typing import Sequence

from life.core.config import now_iso
from life.core.db.util import dumps as _dumps, row as _row


def _source(row):
    return _row(row, json_cols=("config_json",), bool_cols=("enabled",))


def _document(row):
    return _row(row, json_cols=("meta_json",))


def _limit_sql(limit: int | None) -> tuple[str, list]:
    if limit is None:
        return "", []
    return " LIMIT ?", [int(limit)]


# --- sources ---------------------------------------------------------------------------------


def upsert_source(conn, *, key: str, name: str, domain: str, kind: str, url: str,
                  config: dict | None = None, enabled: bool = True) -> int:
    conn.execute(
        """INSERT INTO sources (key, name, domain, kind, url, config_json, enabled)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET name=excluded.name, domain=excluded.domain,
             kind=excluded.kind, url=excluded.url, config_json=excluded.config_json,
             enabled=excluded.enabled""",
        (key, name, domain, kind, url, _dumps(config or {}), int(enabled)),
    )
    conn.commit()
    return conn.execute("SELECT id FROM sources WHERE key=?", (key,)).fetchone()[0]


def list_sources(conn, *, enabled_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM sources"
    if enabled_only:
        sql += " WHERE enabled=1"
    sql += " ORDER BY id"
    return [_source(r) for r in conn.execute(sql).fetchall()]


def disable_sources_except(conn, keys: Sequence[str]) -> int:
    """Disable every source whose key is not in `keys` (rows and their documents are kept).

    Returns how many rows were newly disabled. Sources named in `keys` are left as they are.
    """
    keys = list(keys)
    marks = ",".join("?" for _ in keys)
    where = f"key NOT IN ({marks})" if keys else "1=1"
    cur = conn.execute(f"UPDATE sources SET enabled=0 WHERE enabled=1 AND {where}", keys)
    conn.commit()
    return cur.rowcount


def get_source(conn, source_id: int) -> dict | None:
    return _source(conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone())


def mark_source_checked(conn, source_id: int, *, error: str | None = None) -> None:
    conn.execute("UPDATE sources SET last_checked_at=?, last_error=? WHERE id=?",
                 (now_iso(), error, source_id))
    conn.commit()


# --- documents -------------------------------------------------------------------------------


def find_document(conn, url: str, content_hash: str) -> dict | None:
    return _document(conn.execute(
        "SELECT * FROM documents WHERE url=? AND content_hash=?", (url, content_hash)).fetchone())


def latest_document_for_url(conn, url: str) -> dict | None:
    return _document(conn.execute(
        "SELECT * FROM documents WHERE url=? AND superseded_by IS NULL ORDER BY id DESC LIMIT 1",
        (url,)).fetchone())


def url_is_known(conn, url: str) -> bool:
    return conn.execute("SELECT 1 FROM documents WHERE url=? LIMIT 1", (url,)).fetchone() is not None


def insert_document(conn, *, source_id: int, url: str, title: str, format: str,
                    content_hash: str, raw_path: str, publisher: str | None = None,
                    published_at: str | None = None, parent_id: int | None = None,
                    meta: dict | None = None) -> int:
    try:
        cur = conn.execute(
            """INSERT INTO documents (source_id, parent_id, url, title, publisher, published_at,
                 fetched_at, content_hash, format, raw_path, meta_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (source_id, parent_id, url, title, publisher, published_at, now_iso(), content_hash,
             format, raw_path, _dumps(meta or {})),
        )
        new_id = cur.lastrowid
        conn.execute(
            "UPDATE documents SET superseded_by=? WHERE url=? AND id<>? AND superseded_by IS NULL",
            (new_id, url, new_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return new_id


def get_document(conn, document_id: int) -> dict | None:
    return _document(conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone())


def list_documents(conn, *, status: str | None = None, source_id: int | None = None,
                   limit: int | None = None) -> list[dict]:
    where, params = [], []
    if status is not None:
        where.append("status=?")
        params.append(status)
    if source_id is not None:
        where.append("source_id=?")
        params.append(source_id)
    sql = "SELECT * FROM documents"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    lim_sql, lim_params = _limit_sql(limit)
    return [_document(r) for r in conn.execute(sql + lim_sql, params + lim_params).fetchall()]


def set_document_text(conn, document_id: int, *, text_path: str, text_chars: int) -> None:
    conn.execute(
        "UPDATE documents SET text_path=?, text_chars=?, status='parsed', status_detail=NULL WHERE id=?",
        (text_path, text_chars, document_id))
    conn.commit()


def set_document_status(conn, document_id: int, status: str, detail: str | None = None) -> None:
    conn.execute("UPDATE documents SET status=?, status_detail=? WHERE id=?",
                 (status, detail, document_id))
    conn.commit()


def set_document_meta(conn, document_id: int, meta: dict) -> None:
    conn.execute("UPDATE documents SET meta_json=? WHERE id=?", (_dumps(meta), document_id))
    conn.commit()


# --- sections --------------------------------------------------------------------------------


def replace_sections(conn, document_id: int, sections: list[dict]) -> list[int]:
    ids: list[int] = []
    try:
        conn.execute("DELETE FROM sections WHERE document_id=?", (document_id,))
        for sec in sections:
            cur = conn.execute(
                "INSERT INTO sections (document_id, seq, heading, text_path, text_chars)"
                " VALUES (?, ?, ?, ?, ?)",
                (document_id, sec["seq"], sec.get("heading"), sec["text_path"], sec["text_chars"]))
            ids.append(cur.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ids


def get_section(conn, section_id: int) -> dict | None:
    return _row(conn.execute("SELECT * FROM sections WHERE id=?", (section_id,)).fetchone())


def list_sections(conn, *, document_id: int | None = None, status: str | None = None,
                  limit: int | None = None) -> list[dict]:
    where, params = [], []
    if document_id is not None:
        where.append("document_id=?")
        params.append(document_id)
    if status is not None:
        where.append("status=?")
        params.append(status)
    sql = "SELECT * FROM sections"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY document_id, seq"
    lim_sql, lim_params = _limit_sql(limit)
    return [_row(r) for r in conn.execute(sql + lim_sql, params + lim_params).fetchall()]


def set_section_status(conn, section_id: int, status: str, detail: str | None = None) -> None:
    conn.execute("UPDATE sections SET status=?, status_detail=? WHERE id=?",
                 (status, detail, section_id))
    conn.commit()


def refresh_document_extraction_status(conn, document_id: int) -> None:
    pending = conn.execute(
        "SELECT COUNT(*) FROM sections WHERE document_id=? AND status='pending'",
        (document_id,)).fetchone()[0]
    if pending == 0:
        conn.execute("UPDATE documents SET status='extracted', status_detail=NULL WHERE id=?",
                     (document_id,))
        conn.commit()


# --- lines already read ----------------------------------------------------------------------


def seen_line_hashes(conn, hashes: Sequence[str]) -> set[str]:
    found: set[str] = set()
    hashes = list(hashes)
    for start in range(0, len(hashes), 500):
        chunk = hashes[start:start + 500]
        marks = ",".join("?" * len(chunk))
        found.update(r[0] for r in conn.execute(f"SELECT hash FROM seen_lines WHERE hash IN ({marks})", chunk))
    return found


def add_seen_lines(conn, section_id: int | None, hashes: Sequence[str]) -> None:
    conn.executemany("INSERT OR IGNORE INTO seen_lines (hash, section_id) VALUES (?, ?)",
                     [(h, section_id) for h in hashes])
    conn.commit()
