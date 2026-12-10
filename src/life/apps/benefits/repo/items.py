"""policy.db, the items: a benefit or rule as the pipeline wrote it, with its versions (a snapshot at every
change), the quotes each claim rests on (evidence), the documents it came from (item sources), and the search
by name.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import re
import unicodedata
from typing import Sequence

from life.core.config import now_iso
from life.core.db.util import dumps as _dumps, row as _row

CURRENT_STATUSES = ("시행중", "시행예정", "예고")

_SEARCH_THRESHOLD = 0.15


def _item(row):
    return _row(row, json_cols=("aliases_json", "body_json"), bool_cols=("confirmed",))


def _limit_sql(limit: int | None) -> tuple[str, list]:
    if limit is None:
        return "", []
    return " LIMIT ?", [int(limit)]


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
