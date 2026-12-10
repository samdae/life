"""What the extraction reads, decided by code. See docs/IMPLEMENTATION.md section 8.2.

Government documents say the same thing many times: a booklet, its detailed edition, a Q&A and
an infographic next to a summary; this year's guide repeating most of last year's; a press
release for every group of taxpayers. Before a section goes to the model:

- a reference edition (책자, 상세본, 문답, 인포그래픽 ...) is skipped when its page also offers a
  document that is not one, which says the same in fewer words;
- lines already read in another section are not read again: a section with nothing new is
  skipped, a section with a little new is read as those lines with some context;
- a news post (board source) waits until it mentions something of the owner's situation;
- page numbers, table-of-contents leaders and running headers are dropped.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date

from life.apps.benefits.repo import policy as policy_repo
from life.core.profile import fields

REFERENCE_TITLE = re.compile(r"책자|상세본|상세\s*설명|문답|Q\s*&\s*A|질의\s*응답|인포그래픽|카드\s*뉴스|영문|English",
                             re.IGNORECASE)
REFERENCE_SKIP_NOTE = "같은 곳의 요약 자료로 대신하고 책자·상세본·문답·인포그래픽은 읽지 않습니다"
SEEN_SKIP_NOTE = "이미 읽은 내용과 같습니다"
MIN_LINE_CHARS = 8          # shorter lines (bullets, numbers) neither count as seen nor as new
PARTIAL_MAX_NEW = 0.6       # read only the new lines when at most this share of lines is new
CONTEXT_LINES = 2           # lines kept around each new line in a partial read
GAP = "\n[…]\n"


# --- reference editions ----------------------------------------------------------------------


def reference_reason(policy_conn, document: dict, source: dict) -> str | None:
    """A note when the document is a reference edition with a plainer sibling, else None."""
    if source.get("kind") == "board" or not REFERENCE_TITLE.search(document.get("title") or ""):
        return None
    for other in policy_repo.list_documents(policy_conn, source_id=document["source_id"]):
        if other["id"] == document["id"] or other.get("superseded_by") or other["status"] == "skipped":
            continue
        if other.get("parent_id") is None and other["format"] == "html":
            continue  # the page that links the files is not a summary
        if not REFERENCE_TITLE.search(other.get("title") or ""):
            return REFERENCE_SKIP_NOTE
    return None


# --- lines -----------------------------------------------------------------------------------


def _norm(line: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", line)).strip()


def line_hash(line: str) -> str | None:
    n = _norm(line)
    if len(n) < MIN_LINE_CHARS:
        return None
    return hashlib.sha256(n.encode("utf-8")).hexdigest()


def line_hashes(text: str) -> list[str]:
    return sorted({h for h in (line_hash(line) for line in text.splitlines()) if h})


_PAGE_NUMBER = re.compile(r"^\s*[-–—]?\s*\d{1,4}\s*[-–—]?\s*$")
_LEADER = re.compile(r"(·{3,}|\.{4,}|…{2,}|-{4,}|_{4,})\s*\d{0,4}\s*$")


def compact(text: str) -> str:
    """Drop page numbers, table-of-contents lines and lines repeated as running headers."""
    out: list[str] = []
    seen: set[str] = set()
    blank = False
    for line in text.splitlines():
        if _PAGE_NUMBER.match(line) or _LEADER.search(line):
            continue
        n = _norm(line)
        if not n:
            if not blank and out:
                out.append("")
            blank = True
            continue
        if len(n) >= MIN_LINE_CHARS and len(n) <= 60 and n in seen:
            continue  # a short line met before: a header or footer printed on every page
        seen.add(n)
        out.append(line.rstrip())
        blank = False
    return "\n".join(out).strip() + "\n"


def new_lines_view(text: str, seen: set[str]) -> tuple[str, int, int]:
    """(text to read, new lines, counted lines). The text is the whole section when most of it is
    new, the new lines with a little context when a little is new, '' when nothing is."""
    lines = text.splitlines()
    marks = [line_hash(line) for line in lines]
    counted = [i for i, h in enumerate(marks) if h]
    new = [i for i in counted if marks[i] not in seen]
    if not counted:
        return text, 0, 0
    if not new:
        return "", 0, len(counted)
    if len(new) / len(counted) > PARTIAL_MAX_NEW:
        return text, len(new), len(counted)
    keep: set[int] = set()
    for i in new:
        keep.update(range(max(0, i - CONTEXT_LINES), min(len(lines), i + CONTEXT_LINES + 1)))
    pieces: list[str] = []
    run: list[str] = []
    last = None
    for i in sorted(keep):
        if last is not None and i != last + 1:
            pieces.append("\n".join(run))
            run = []
        run.append(lines[i])
        last = i
    if run:
        pieces.append("\n".join(run))
    return GAP.join(pieces) + "\n", len(new), len(counted)


def backfill_seen_lines(policy_conn) -> int:
    """Record the lines of sections read before line tracking existed. Runs once: only while
    nothing has been recorded yet."""
    if policy_conn.execute("SELECT 1 FROM seen_lines LIMIT 1").fetchone():
        return 0
    from life.core import config

    rows = policy_conn.execute(
        """SELECT s.id, s.text_path FROM sections s JOIN documents d ON d.id = s.document_id
           WHERE s.status='extracted' AND json_extract(d.meta_json, '$.catalog') IS NULL""").fetchall()
    added = 0
    for section_id, text_path in rows:
        try:
            text = config.data_path(text_path).read_text(encoding="utf-8")
        except OSError:
            continue
        hashes = line_hashes(text)
        policy_repo.add_seen_lines(policy_conn, section_id, hashes)
        added += len(hashes)
    return added


# --- the owner's words -----------------------------------------------------------------------

_ALWAYS = ("지원금", "바우처", "누구나", "모든 국민", "전 국민")


def owner_terms(profile: dict, as_of: date) -> set[str]:
    """Words a news post about the owner's situation would use. Unknown values add the words of
    every possibility, so an empty profile lets every post through."""
    d = fields.derive(profile, as_of=as_of)
    terms: set[str] = set(_ALWAYS)

    def maybe(value) -> bool:
        return value is None or bool(value)

    if maybe(d.get("is_employee")):
        terms.update(("근로자", "직장인", "연말정산", "근로소득", "총급여", "육아휴직", "근로장려금"))
    if maybe(d.get("is_freelancer")):
        terms.update(("프리랜서", "인적용역", "사업소득", "종합소득세", "3.3%"))
    if maybe(d.get("is_business_owner")) or "창업" in (profile.get("planned_events") or []):
        terms.update(("사업자", "소상공인", "자영업", "부가가치세", "부가세", "종합소득세", "간이과세", "창업"))
    if maybe(d.get("children_count")):
        terms.update(("자녀", "아동", "육아", "보육", "양육", "자녀장려금", "부모급여", "출산"))
    if maybe(profile.get("expecting_child")) or "출산" in (profile.get("planned_events") or []):
        terms.update(("출산", "임신", "임산부", "산모", "난임"))
    if maybe(d.get("has_spouse")):
        terms.update(("배우자", "맞벌이", "신혼", "부부"))
    if "결혼" in (profile.get("planned_events") or []):
        terms.update(("결혼", "혼인", "신혼"))
    if maybe(d.get("is_homeless")) or profile.get("housing_type") in (None, "전세", "월세"):
        terms.update(("무주택", "월세", "전세", "임차", "청약", "주거", "임대주택"))
    houses = profile.get("houses_owned")
    if houses is None or houses > 0 or "주택 구입" in (profile.get("planned_events") or []):
        terms.update(("재산세", "종합부동산세", "종부세", "주택담보", "1주택", "양도소득세", "취득세"))
    age = d.get("age")
    if age is None or age <= 39:
        terms.update(("청년",))
    if age is None or age >= 55:
        terms.update(("노인", "어르신", "기초연금", "노후"))
    if (profile.get("dependent_parents_count") or 0) > 0 or profile.get("dependent_parents_count") is None:
        terms.update(("부양가족", "노부모", "경로우대", "직계존속"))
    if maybe(profile.get("disabled_self")) or maybe(profile.get("disabled_family")):
        terms.update(("장애인",))
    if profile.get("income_band") in (None, "기준 중위소득 50% 이하", "51~75%", "76~100%"):
        terms.update(("저소득", "차상위", "기초생활", "근로장려금", "중위소득"))
    for option in profile.get("special_status") or []:
        if option != "없음":
            terms.update(re.split(r"[·]", option))
    for key in ("region_sido", "region_sigungu"):
        value = (profile.get(key) or "").split()
        if value:
            stem = value[0]
            terms.add(stem[:-1] if len(stem) > 2 and stem[-1] in "도시군구" else stem)
    return {t for t in terms if t}


def relevance(title: str, text: str, terms: set[str], *, head_chars: int = 4000) -> tuple[int, list[str]]:
    """(score, words found): distinct owner words in the title and the start of the text."""
    hay = (title or "") + "\n" + text[:head_chars]
    hits = sorted(t for t in terms if t in hay)
    return len(hits), hits
