"""Repository functions for policy.db. See docs/IMPLEMENTATION.md section 4.3."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from typing import Any, Sequence

from life.core.config import now_iso

CURRENT_STATUSES = ("시행중", "시행예정", "예고")

_SEARCH_THRESHOLD = 0.15


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _row(row: sqlite3.Row | None, *, json_cols: Sequence[str] = (),
         bool_cols: Sequence[str] = ()) -> dict | None:
    """Convert a row: decode '<name>_json' columns to '<name>' and flags to bool."""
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


def _source(row):
    return _row(row, json_cols=("config_json",), bool_cols=("enabled",))


def _document(row):
    return _row(row, json_cols=("meta_json",))


def _item(row):
    return _row(row, json_cols=("aliases_json", "body_json"), bool_cols=("confirmed",))


def _entry(row):
    return _row(row, json_cols=("fields_json", "conds_json"))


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


# --- items -----------------------------------------------------------------------------------


def get_item(conn, item_id: int) -> dict | None:
    return _item(conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())


def get_item_by_key(conn, key: str) -> dict | None:
    return _item(conn.execute("SELECT * FROM items WHERE key=?", (key,)).fetchone())


def list_items(conn, *, domain: str | None = None,
               statuses: Sequence[str] | None = CURRENT_STATUSES,
               limit: int | None = None) -> list[dict]:
    where, params = [], []
    if domain is not None:
        where.append("domain=?")
        params.append(domain)
    if statuses is not None:
        statuses = list(statuses)
        if not statuses:
            return []
        where.append("status IN (%s)" % ",".join("?" * len(statuses)))
        params.extend(statuses)
    sql = "SELECT * FROM items"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    lim_sql, lim_params = _limit_sql(limit)
    return [_item(r) for r in conn.execute(sql + lim_sql, params + lim_params).fetchall()]


_NORM_RE = re.compile(r"[^가-힣ㄱ-ㅎㅏ-ㅣa-z0-9]")


def _norm(s: str) -> str:
    return _NORM_RE.sub("", unicodedata.normalize("NFKC", s or "").lower())


def _bigrams(s: str) -> set[str]:
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _name_score(nq: str, bq: set[str], name: str) -> float:
    nn = _norm(name)
    if not nn:
        return 0.0
    if nq == nn:
        return 1.0
    if len(nq) >= 2 and len(nn) >= 2 and (nq in nn or nn in nq):
        return 0.8
    bn = _bigrams(nn)
    union = bq | bn
    if not union:
        return 0.0
    return len(bq & bn) / len(union)


def search_items(conn, query: str, *, domain: str | None = None, limit: int = 5,
                 statuses: Sequence[str] | None = None) -> list[tuple[dict, float]]:
    nq = _norm(query)
    if not nq:
        return []
    bq = _bigrams(nq)
    terms = [t for t in (_norm(t) for t in (query or "").split()) if len(t) >= 2]
    scored: list[tuple[dict, float]] = []
    for item in list_items(conn, domain=domain, statuses=statuses):
        names = [item["title"], *item["aliases"]]
        name_score = max(_name_score(nq, bq, n) for n in names)
        bonus = 0.0
        if terms:
            ns = _norm(item["summary"])
            bonus = 0.1 * (sum(1 for t in terms if t in ns) / len(terms))
        score = min(1.0, name_score + bonus)
        if score >= _SEARCH_THRESHOLD:
            scored.append((item, score))
    scored.sort(key=lambda p: (-p[1], p[0]["id"]))
    return scored[:limit]


_SLUG_STRIP_RE = re.compile(r"[^가-힣ㄱ-ㅎㅏ-ㅣA-Za-z0-9-]")


def unique_item_key(conn, domain: str, title: str) -> str:
    slug = re.sub(r"\s+", "-", title.strip())
    slug = _SLUG_STRIP_RE.sub("", slug).lower()[:60]
    base = f"{domain}.{slug}"
    key, n = base, 1
    while conn.execute("SELECT 1 FROM items WHERE key=?", (key,)).fetchone():
        n += 1
        key = f"{base}-{n}"
    return key


def _add_source_row(conn, item_id: int, document_id: int, section_id: int | None,
                    stale: bool, now: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO item_sources (item_id, document_id, section_id, stale, added_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (item_id, document_id, section_id, int(stale), now))


def _write_version(conn, item_id: int, change_summary: str | None, document_id: int,
                   now: str) -> None:
    snapshot = get_item(conn, item_id)
    conn.execute(
        "INSERT INTO item_versions (item_id, version, snapshot_json, change_summary,"
        " document_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (item_id, snapshot["current_version"], _dumps(snapshot), change_summary, document_id, now))


def insert_item(conn, *, key: str, domain: str, kind: str, title: str, aliases: list[str],
                summary: str, status: str, confirmed: bool, effective_from: str | None,
                effective_to: str | None, tax_year: int | None, basis_note: str | None,
                as_of: str | None, body: dict, document_id: int,
                section_id: int | None) -> int:
    now = now_iso()
    try:
        cur = conn.execute(
            """INSERT INTO items (key, domain, kind, title, aliases_json, summary, status, confirmed,
                 effective_from, effective_to, tax_year, basis_note, as_of, body_json,
                 current_version, first_seen_at, updated_at, last_verified_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
            (key, domain, kind, title, _dumps(aliases), summary, status, int(confirmed),
             effective_from, effective_to, tax_year, basis_note, as_of, _dumps(body),
             now, now, now))
        item_id = cur.lastrowid
        _write_version(conn, item_id, None, document_id, now)
        _add_source_row(conn, item_id, document_id, section_id, False, now)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return item_id


def update_item(conn, item_id: int, *, title: str, aliases: list[str], summary: str, kind: str,
                status: str, confirmed: bool, effective_from: str | None, effective_to: str | None,
                tax_year: int | None, basis_note: str | None, as_of: str | None, body: dict,
                document_id: int, section_id: int | None, change_summary: str | None) -> int:
    now = now_iso()
    try:
        conn.execute(
            """UPDATE items SET title=?, aliases_json=?, summary=?, kind=?, status=?, confirmed=?,
                 effective_from=?, effective_to=?, tax_year=?, basis_note=?, as_of=?, body_json=?,
                 current_version=current_version+1, updated_at=?, last_verified_at=?,
                 ended_at=CASE WHEN ?='종료' THEN ended_at ELSE NULL END,
                 ended_reason=CASE WHEN ?='종료' THEN ended_reason ELSE NULL END
               WHERE id=?""",
            (title, _dumps(aliases), summary, kind, status, int(confirmed), effective_from,
             effective_to, tax_year, basis_note, as_of, _dumps(body), now, now, status, status,
             item_id))
        _write_version(conn, item_id, change_summary, document_id, now)
        _add_source_row(conn, item_id, document_id, section_id, False, now)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return conn.execute("SELECT current_version FROM items WHERE id=?", (item_id,)).fetchone()[0]


def touch_item_verified(conn, item_id: int, *, document_id: int, section_id: int | None,
                        stale: bool = False) -> None:
    now = now_iso()
    _add_source_row(conn, item_id, document_id, section_id, stale, now)
    if not stale:
        conn.execute("UPDATE items SET last_verified_at=? WHERE id=?", (now, item_id))
    conn.commit()


def end_item(conn, item_id: int, *, ended_at: str, reason: str) -> None:
    conn.execute(
        "UPDATE items SET status='종료', ended_at=?, ended_reason=?, updated_at=? WHERE id=?",
        (ended_at, reason, now_iso(), item_id))
    conn.commit()


def add_evidence(conn, item_id: int, version: int, rows: list[dict]) -> None:
    try:
        for r in rows:
            conn.execute(
                "INSERT INTO item_evidence (item_id, version, field, claim, quote, document_id,"
                " section_id, verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (item_id, version, r["field"], r["claim"], r["quote"], r["document_id"],
                 r.get("section_id"), int(bool(r["verified"]))))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def list_evidence(conn, item_id: int, *, version: int | None = None) -> list[dict]:
    if version is None:
        row = conn.execute("SELECT current_version FROM items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            return []
        version = row[0]
    rows = conn.execute(
        "SELECT * FROM item_evidence WHERE item_id=? AND version=? ORDER BY id",
        (item_id, version)).fetchall()
    return [_row(r, bool_cols=("verified",)) for r in rows]


def list_item_sources(conn, item_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT s.id, s.item_id, s.document_id, s.section_id, s.stale, s.added_at,
                  d.title AS doc_title, d.url AS doc_url, d.publisher AS doc_publisher,
                  d.published_at AS doc_published_at, d.format AS doc_format,
                  sec.heading AS section_heading, sec.text_path AS section_text_path
           FROM item_sources s
           JOIN documents d ON d.id = s.document_id
           LEFT JOIN sections sec ON sec.id = s.section_id
           WHERE s.item_id=? ORDER BY s.id""", (item_id,)).fetchall()
    return [_row(r, bool_cols=("stale",)) for r in rows]


def list_versions(conn, item_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM item_versions WHERE item_id=? ORDER BY version DESC",
                        (item_id,)).fetchall()
    return [_row(r, json_cols=("snapshot_json",)) for r in rows]


# --- catalog entries -------------------------------------------------------------------------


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
