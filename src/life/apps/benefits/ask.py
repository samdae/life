"""What 정부 혜택 hands over for 물어보기 (the chat answers a question from the documents the apps
hold): the items a question is about, each with the text the model reads and the text its quotes are
checked against, and the title and page of an item a question was asked about. Registered in
routes.py as APP.answer_context and APP.subjects. docs/impl/30-apps-benefits.md

The asking itself (the queue, the model call, checking the quotes, the page) is the chat's:
life/assistant/chat/ask.py.
"""

from __future__ import annotations

import re
import unicodedata

from life.apps.benefits.pipeline.match import _read_section, source_text_for_item
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core import config
from life.core.evidence import quote_in_text
from life.core.report import Source

_NORM_RE = re.compile(r"[^가-힣ㄱ-ㅎㅏ-ㅣa-z0-9]")
_MIN_SCORE = 0.1


def _norm(s: str) -> str:
    return _NORM_RE.sub("", unicodedata.normalize("NFKC", s or "").lower())


def _bg(s: str) -> set[str]:
    n = _norm(s)
    return {n[i:i + 2] for i in range(len(n) - 1)}


# Everyday words (normalized) -> the official names the items use, so "IRP" finds
# "연금계좌 세액공제". Only added to the search words; the question the model reads is unchanged.
QUESTION_TERMS = {
    "irp": "퇴직연금 연금계좌",
    "개인형퇴직연금": "연금계좌",
    "연금저축": "연금계좌",
    "노란우산": "노란우산공제 소기업소상공인 공제부금",
    "isa": "개인종합자산관리계좌",
    "종소세": "종합소득세",
}


def search_words(question: str) -> str:
    n = _norm(question)
    extra = [words for key, words in QUESTION_TERMS.items() if key in n]
    return " ".join([question, *extra])


def _item_text(item: dict) -> str:
    body = item["body"]
    parts = [item["summary"], body.get("audience") or "", (body.get("benefit") or {}).get("text") or ""]
    parts += [c.get("text") or "" for c in body.get("conditions") or []]
    parts += [a.get("text") or "" for a in body.get("actions") or []]
    return " ".join(parts)


def rank_for_question(policy_conn, question: str, *, limit: int) -> list[dict]:
    """The items closest to a question, by the two-letter pieces its words share with an item's
    names (0.6) and text (0.4); the closest first, at most `limit`."""
    qb = _bg(search_words(question))
    scored: list[tuple[float, int, dict]] = []
    for item in policy_repo.list_items(policy_conn):
        name = max((len(_bg(n) & qb) / max(1, len(_bg(n))) for n in [item["title"], *item["aliases"]]),
                   default=0.0)
        text = len(qb & _bg(_item_text(item))) / max(1, len(qb))
        score = 0.6 * name + 0.4 * text
        if score >= _MIN_SCORE:
            scored.append((score, item["id"], item))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [t[2] for t in scored[:max(0, limit)]]


def _doc_for_quote(policy_conn, item: dict, quote: str) -> tuple[str | None, str | None]:
    """The document a quote is from: the first of the item's sources that holds it, else its first
    source."""
    sources = policy_repo.list_item_sources(policy_conn, item["id"])
    for src in sources:
        if src["section_text_path"]:
            text = _read_section({"text_path": src["section_text_path"]})
            if quote_in_text(quote, text):
                return src["doc_title"], src["doc_url"]
    if sources:
        return sources[0]["doc_title"], sources[0]["doc_url"]
    return None, None


def _row(me_conn, item: dict) -> dict:
    """An item as the model reads it in items.json, with the member's own verdict on it."""
    match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
    return {"id": item["id"], "key": item["key"], "title": item["title"], "summary": item["summary"],
            "kind": item["kind"], "status": item["status"], "confirmed": item["confirmed"],
            "tax_year": item["tax_year"], "basis_note": item["basis_note"], "body": item["body"],
            "my_verdict": ({"verdict": match["verdict"], "headline": match["headline"],
                            "why": match["why"]} if match else None)}


def context(ctx, question: str, subject: dict | None = None) -> dict | None:
    """APP.answer_context: the item the question was asked about (subject {"item_id": n}) first, then
    the items closest to it (config ask_items). The item asked about gets three times the text."""
    cfg = config.settings()
    policy = ctx.policy
    item_id = (subject or {}).get("item_id")
    focus = policy_repo.get_item(policy, item_id) if item_id is not None else None
    items = [focus] if focus is not None else []
    for item in rank_for_question(policy, question, limit=cfg.ask_items):
        if all(item["id"] != i["id"] for i in items):
            items.append(item)
    if not items:
        return None
    sources = []
    for item in items:
        is_focus = focus is not None and item["id"] == focus["id"]
        windows, full = source_text_for_item(policy, item, max_chars=cfg.ask_source_chars * (3 if is_focus else 1))
        sources.append(Source(key=item["key"], row=_row(ctx.me, item), text=windows, full=full,
                              doc_of=lambda quote, item=item: _doc_for_quote(policy, item, quote)))
    return {"focus": focus["title"] if focus is not None else None, "sources": sources}


def subjects(ctx, ids) -> dict[int, dict]:
    """APP.subjects: the items among `ids`, each with its title and its page."""
    out: dict[int, dict] = {}
    for item_id in ids:
        row = policy_repo.get_item(ctx.policy, item_id)
        if row is not None:
            out[item_id] = {"title": row["title"], "url": f"/items/{item_id}"}
    return out
