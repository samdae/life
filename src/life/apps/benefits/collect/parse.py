"""Parsing collected documents: text extraction (life.core.doctext), sections, the tax year, parse_pending.

docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Sequence
from datetime import date

from life.apps.benefits.repo import policy as policy_repo
from life.core import config
from life.core.doctext import (MIN_TEXT_CHARS, UnreadableDocument, _decode_text, _meaningful_chars,  # noqa: F401
                               _normalize, _PAGE_MARKER, html_to_text, hwp_to_text, hwpx_to_text, pdf_to_text)

log = logging.getLogger("life.collect.parse")

HEADING_MAX_CHARS = 60
_HEADING_CHARS = re.compile(r"[가-힣A-Za-z]")
_SHINGLE_SIZE = 6
_DUPLICATE_SHARE = 0.9

# --- sections ------------------------------------------------------------------------------------


def _chunk_lines(lines: list[str], max_chars: int) -> list[str]:
    """Pack lines into pieces of at most max_chars. A single over-long line is cut."""
    pieces: list[str] = []
    current: list[str] = []
    size = 0
    for line in lines:
        while len(line) > max_chars:
            if current:
                pieces.append("\n".join(current))
                current, size = [], 0
            pieces.append(line[:max_chars])
            line = line[max_chars:]
        added = len(line) + (1 if current else 0)
        if current and size + added > max_chars:
            pieces.append("\n".join(current))
            current, size = [], 0
            added = len(line)
        current.append(line)
        size += added
    if current:
        pieces.append("\n".join(current))
    return pieces


def _heading_of(text: str) -> str | None:
    for line in text.split("\n"):
        line = line.strip()
        if not line or _PAGE_MARKER.match(line) or not _HEADING_CHARS.search(line):
            continue
        return line if len(line) < HEADING_MAX_CHARS else None
    return None


def split_sections(text: str, *, max_chars: int) -> list[tuple[str | None, str]]:
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # Paragraphs: runs of non-blank lines. A page marker always starts a new paragraph.
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if not line.strip():
            if current:
                paragraphs.append(current)
                current = []
            continue
        if _PAGE_MARKER.match(line.strip()) and current:
            paragraphs.append(current)
            current = []
        current.append(line)
    if current:
        paragraphs.append(current)

    # Paragraphs that are too long on their own become several pieces.
    pieces: list[str] = []
    for paragraph in paragraphs:
        joined = "\n".join(paragraph)
        if len(joined) <= max_chars:
            pieces.append(joined)
        else:
            pieces.extend(_chunk_lines(paragraph, max_chars))

    sections: list[str] = []
    buffer: list[str] = []
    size = 0
    for piece in pieces:
        added = len(piece) + (2 if buffer else 0)
        if buffer and size + added > max_chars:
            sections.append("\n\n".join(buffer))
            buffer, size = [], 0
            added = len(piece)
        buffer.append(piece)
        size += added
    if buffer:
        sections.append("\n\n".join(buffer))
    return [(_heading_of(section), section) for section in sections]


# --- parse_pending -------------------------------------------------------------------------------



def _write_text(rel: str, text: str) -> None:
    path = config.data_path(rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _document_text(doc: dict, data: bytes, selectors: Sequence[str]) -> str:
    fmt = doc["format"]
    if fmt == "html":
        return html_to_text(data, selectors=selectors)
    if fmt == "pdf":
        return pdf_to_text(data)
    if fmt == "hwpx":
        return hwpx_to_text(data)
    if fmt == "hwp":
        return hwp_to_text(data)
    if fmt == "txt":
        return _decode_text(data)
    raise ValueError(f"unsupported format: {fmt}")


def _shingles(text: str) -> set[str]:
    """All 6-character substrings of the text reduced to Hangul, ASCII letters and digits."""
    reduced = "".join(
        ch for ch in unicodedata.normalize("NFKC", text).lower()
        if "가" <= ch <= "힣" or ("a" <= ch <= "z") or ("0" <= ch <= "9")
    )
    return {reduced[i:i + _SHINGLE_SIZE] for i in range(len(reduced) - _SHINGLE_SIZE + 1)}


_ATTRIBUTION_FULL = re.compile(r"(20\d\d)\s*년?\s*귀속")
_ATTRIBUTION_SHORT = re.compile(r"[’'‘`](\d\d)\s*년\s*귀속")
_TITLE_YEAR = re.compile(r"(20\d\d)\s*년")
_TEXT_HEAD_CHARS = 3000


def target_tax_year(today: date) -> int:
    """The income year whose year-end settlement is the next one to do, or is being done."""
    # January..March is still the settlement of the year that just ended; from April on the
    # next one (this year's income) is the one coming up.
    return today.year - 1 if today.month <= 3 else today.year


def _attribution_year(text: str) -> int | None:
    full = _ATTRIBUTION_FULL.search(text)
    if full:
        return int(full.group(1))
    short = _ATTRIBUTION_SHORT.search(text)
    if short:
        return 2000 + int(short.group(1))
    return None


def cycle_tax_year(title: str, text: str) -> int | None:
    """The income year a year-end settlement document belongs to, or None."""
    year = _attribution_year(title)
    if year is not None:
        return year
    match = _TITLE_YEAR.search(title)
    if match:
        return int(match.group(1))
    # The title says nothing: the text's opening is where an edition names its year.
    return _attribution_year(text[:_TEXT_HEAD_CHARS])


def _stamp_tax_year(conn, doc: dict, text: str) -> None:
    """Record which income year a year-end document belongs to, unless the meta already says."""
    meta = dict(doc.get("meta") or {})
    if "tax_year" in meta:
        return
    year = cycle_tax_year(doc["title"], text)
    if year is None:
        return
    meta.update({
        "tax_year": year,
        "as_of": f"{year}-12-31",
        "basis": "previous_year" if year < target_tax_year(config.today_local()) else "current",
    })
    policy_repo.set_document_meta(conn, doc["id"], meta)


def parse_pending(conn) -> dict:
    stats = {"parsed": 0, "skipped": 0, "errors": 0}
    pending = policy_repo.list_documents(conn, status="fetched")
    if not pending:
        return stats
    pending.sort(key=lambda d: (d.get("parent_id") is not None, d["id"]))  # parents first
    parsed_now: set[int] = set()
    parent_shingles: dict[int, set[str]] = {}
    parents = {d["parent_id"] for d in policy_repo.list_documents(conn) if d.get("parent_id")}
    config_by_source: dict[int, dict] = {}
    section_chars = config.settings().section_chars

    for doc in pending:
        doc_id = doc["id"]
        try:
            if doc.get("superseded_by"):
                policy_repo.set_document_status(
                    conn, doc_id, "skipped", "더 새로운 버전이 수집되어 읽지 않습니다."
                )
                stats["skipped"] += 1
                continue
            source_id = doc["source_id"]
            if source_id not in config_by_source:
                source = policy_repo.get_source(conn, source_id) or {}
                config_by_source[source_id] = source.get("config") or {}
            source_config = config_by_source[source_id]
            raw = config.data_path(doc["raw_path"])
            text = _document_text(doc, raw.read_bytes(), list(source_config.get("selectors") or []))
            if source_config.get("cycle") == "yearend":
                _stamp_tax_year(conn, doc, text)
            meaningful = _meaningful_chars(text)
            minimum = MIN_TEXT_CHARS
            if doc.get("parent_id") is None:
                # A page that is only a list of links, or a table that is still empty, is longer
                # than the general minimum; the source says how much text is worth reading.
                minimum = max(minimum, int(source_config.get("min_chars") or 0))
            if meaningful < minimum:
                if doc_id in parents:
                    detail = f"본문이 짧아({meaningful}자) 첨부 파일만 읽습니다."
                else:
                    detail = f"읽을 수 있는 글자가 너무 적어({meaningful}자) 건너뜁니다."
                policy_repo.set_document_status(conn, doc_id, "skipped", detail)
                stats["skipped"] += 1
                continue
            parent_id = doc.get("parent_id")
            if parent_id is not None:
                parent = policy_repo.get_document(conn, parent_id)
                if parent and parent.get("text_path") and parent["status"] in ("parsed", "extracted"):
                    if parent_id not in parent_shingles:
                        parent_text = config.data_path(parent["text_path"]).read_text(encoding="utf-8")
                        parent_shingles[parent_id] = _shingles(parent_text)
                    theirs = parent_shingles[parent_id]
                    mine = _shingles(text)
                    if mine and theirs:
                        common = len(mine & theirs)
                        if common / len(mine) >= _DUPLICATE_SHARE:
                            policy_repo.set_document_status(
                                conn, doc_id, "skipped",
                                "게시글 본문과 같은 내용이라 첨부 파일은 따로 읽지 않습니다.",
                            )
                            stats["skipped"] += 1
                            continue
                        if parent_id in parsed_now and common / len(theirs) >= _DUPLICATE_SHARE:
                            detail = "첨부 파일에 같은 내용이 더 자세히 있어 첨부 파일만 읽습니다."
                            for section in policy_repo.list_sections(conn, document_id=parent_id):
                                policy_repo.set_section_status(conn, section["id"], "skipped", detail)
                            policy_repo.set_document_status(conn, parent_id, "skipped", detail)
                            parsed_now.discard(parent_id)
                            stats["parsed"] -= 1
                            stats["skipped"] += 1
            text_rel = f"text/{doc_id}.txt"
            _write_text(text_rel, text)
            sections = []
            for seq, (heading, body) in enumerate(split_sections(text, max_chars=section_chars), start=1):
                rel = f"text/{doc_id}/{seq:04d}.txt"
                _write_text(rel, body)
                sections.append({"seq": seq, "heading": heading, "text_path": rel, "text_chars": len(body)})
            policy_repo.set_document_text(conn, doc_id, text_path=text_rel, text_chars=len(text))
            policy_repo.replace_sections(conn, doc_id, sections)
            stats["parsed"] += 1
            parsed_now.add(doc_id)
        except UnreadableDocument as exc:
            policy_repo.set_document_status(conn, doc_id, "skipped", str(exc))
            stats["skipped"] += 1
        except Exception as exc:  # one bad document must not stop the others
            log.exception("parsing document %s failed", doc_id)
            policy_repo.set_document_status(conn, doc_id, "error", f"읽는 중 오류: {type(exc).__name__}: {exc}"[:500])
            stats["errors"] += 1
    return stats
