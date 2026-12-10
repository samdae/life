"""물어보기: free-form questions about the collected items, answered from the sources with quotes.
docs/impl/41-assistant-chat.md section 8"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata

from life.core import config
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.assistant.chat import repo as chat_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.provider import LLMProvider, get_provider, load_schema, render_prompt
from life.core.evidence import quote_in_text
from life.apps.benefits.pipeline.match import _read_section, source_text_for_item
from life.apps.benefits.pipeline.point import profile_json_text

log = logging.getLogger("life.pipeline")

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


def submit_question(question: str, item_id: int | None = None, member_id: int = db_conn.OWNER_ID) -> int:
    conn = db_conn.connect_member(member_id)
    try:
        return chat_repo.create_ask(conn, question, item_id=item_id)
    finally:
        conn.close()


def item_of(policy_conn, item_id: int | None) -> dict | None:
    """The item a question is asked about; None when there is no such item (or none was named)."""
    return policy_repo.get_item(policy_conn, item_id) if item_id else None


def item_titles(policy_conn, asks: list[dict]) -> dict[int, str]:
    """{item id: its title} for the questions that were asked about an item, for the page's list."""
    titles: dict[int, str] = {}
    for ask in asks:
        iid = ask.get("item_id")
        if iid and iid not in titles:
            row = policy_repo.get_item(policy_conn, iid)
            titles[iid] = row["title"] if row else ""
    return titles


def _item_text(item: dict) -> str:
    body = item["body"]
    parts = [item["summary"], body.get("audience") or "", (body.get("benefit") or {}).get("text") or ""]
    parts += [c.get("text") or "" for c in body.get("conditions") or []]
    parts += [a.get("text") or "" for a in body.get("actions") or []]
    return " ".join(parts)


def rank_for_question(policy_conn, question: str, *, limit: int) -> list[dict]:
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
    sources = policy_repo.list_item_sources(policy_conn, item["id"])
    for src in sources:
        if src["section_text_path"]:
            text = _read_section({"text_path": src["section_text_path"]})
            if quote_in_text(quote, text):
                return src["doc_title"], src["doc_url"]
    if sources:
        return sources[0]["doc_title"], sources[0]["doc_url"]
    return None, None


def _answer(policy_conn, me_conn, ask: dict, provider: LLMProvider) -> dict:
    cfg = config.settings()
    items: list[dict] = []
    focus = policy_repo.get_item(policy_conn, ask["item_id"]) if ask["item_id"] is not None else None
    if focus is not None:
        items.append(focus)
    for item in rank_for_question(policy_conn, ask["question"], limit=cfg.ask_items):
        if all(item["id"] != i["id"] for i in items):
            items.append(item)

    profile = profile_repo.get_profile(me_conn)
    item_rows, files, fulls, owners, index = [], {}, {}, {}, []
    for n, item in enumerate(items, 1):
        is_focus = focus is not None and item["id"] == focus["id"]
        max_chars = cfg.ask_source_chars * (3 if is_focus else 1)
        windows, full = source_text_for_item(policy_conn, item, max_chars=max_chars)
        name = f"sources/{n}.txt"
        files[name], fulls[name], owners[name] = windows, full, item
        index.append(f"- {item['key']}: {name}")
        match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
        item_rows.append({
            "id": item["id"], "key": item["key"], "title": item["title"], "summary": item["summary"],
            "kind": item["kind"], "status": item["status"], "confirmed": item["confirmed"],
            "tax_year": item["tax_year"], "basis_note": item["basis_note"], "body": item["body"],
            "my_verdict": ({"verdict": match["verdict"], "headline": match["headline"],
                            "why": match["why"]} if match else None)})
    files = {"items.json": json.dumps(item_rows, ensure_ascii=False), **files}
    prompt = render_prompt(
        "ask", today=config.today_local().isoformat(), question=ask["question"],
        focus_item=focus["title"] if focus else "없음", profile_json=profile_json_text(profile),
        source_index="\n".join(index) if index else "없음")
    result = provider.run("ask", prompt, schema=load_schema("ask"), tier="smart", files=files)
    data = result.data
    citations = []
    for c in data["citations"]:
        full = fulls.get(c["file"])
        verified = full is not None and quote_in_text(c["quote"], full)
        title = url = None
        if c["file"] in owners:
            title, url = _doc_for_quote(policy_conn, owners[c["file"]], c["quote"])
        citations.append({"file": c["file"], "quote": c["quote"], "verified": verified,
                          "doc_title": title, "doc_url": url})
    return {"answer": data["answer"], "citations": citations, "uncertain": data["uncertain"],
            "missing": data["missing"], "followups": data["followups"]}


def _members() -> list[int]:
    family = db_conn.connect_family()
    try:
        return [m["id"] for m in family_repo.list_members(family)]
    finally:
        family.close()


def process_next(provider: LLMProvider | None = None) -> bool:
    """Answer one waiting question; each member's questions are in their own file."""
    for member_id in _members():
        if _process_member(member_id, provider):
            return True
    return False


def _process_member(member_id: int, provider: LLMProvider | None) -> bool:
    me = db_conn.connect_member(member_id)
    try:
        ask = chat_repo.claim_next_ask(me)
        if ask is None:
            return False
        policy = None
        try:
            policy = db_conn.connect_policy()
            answer = _answer(policy, me, ask, provider or get_provider())
            chat_repo.finish_ask(me, ask["id"], answer=answer)
        except Exception as exc:
            log.exception("ask %s failed", ask["id"])
            chat_repo.finish_ask(me, ask["id"], error=f"답변을 만들지 못했습니다: {exc}")
        finally:
            if policy is not None:
                policy.close()
        return True
    finally:
        me.close()


_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()


def _loop(poll_seconds: float) -> None:
    while not _stop.is_set():
        did = False
        try:
            did = process_next()
        except Exception:
            log.exception("ask worker iteration failed")
        if not did:
            _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = 2.0) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-ask-worker",
                                   daemon=True)
        _thread.start()


def stop_worker(timeout: float = 5.0) -> None:
    """Stop the worker thread (used by tests; the app lets the daemon thread die with it)."""
    global _thread
    with _lock:
        thread = _thread
        _stop.set()
    if thread is not None:
        thread.join(timeout)
    with _lock:
        _thread = None
