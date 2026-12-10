"""물어보기: a question answered from the documents the apps hold, with quotes of the source.
docs/impl/41-assistant-chat.md section 8

A question waits in the member's file (asks) until the worker answers it. The apps hand over what
they know for it (registry.answer_contexts: sources as life.core.report.Source); the model reads
them as files (items.json, sources/N.txt) and every quote it gives is checked against the whole
text of the file it names. Which app a source is from the chat does not know.
"""

from __future__ import annotations

import json
import logging
import threading

from life.assistant.chat import repo as chat_repo
from life.core import config, registry
from life.core import family as family_repo
from life.core.context import Ctx
from life.core.db import conn as db_conn
from life.core.evidence import quote_in_text
from life.core.llm.provider import LLMProvider, get_provider, load_schema, render_prompt
from life.core.profile import repo as profile_repo
from life.core.profile.text import profile_json_text

log = logging.getLogger("life.pipeline")


def submit_question(question: str, item_id: int | None = None, member_id: int = db_conn.OWNER_ID) -> int:
    conn = db_conn.connect_member(member_id)
    try:
        return chat_repo.create_ask(conn, question, item_id=item_id)
    finally:
        conn.close()


def subject_of(ask: dict) -> dict | None:
    """What a question was asked about, as the apps take it (asks.item_id), or None."""
    return {"item_id": ask["item_id"]} if ask.get("item_id") is not None else None


def subjects(ctx: Ctx, ids) -> dict:
    """{id: {"title", "url"}} of the things questions were asked about, from the app that knows each."""
    return registry.subjects(ctx, ids)


def _answer(ctx: Ctx, ask: dict, provider: LLMProvider) -> dict:
    got = registry.answer_contexts(ctx, ask["question"], subject_of(ask))
    focus = next((g["focus"] for g in got if g.get("focus")), None)
    rows, files, by_file, index = [], {}, {}, []
    for n, source in enumerate((s for g in got for s in g.get("sources") or []), 1):
        name = f"sources/{n}.txt"
        files[name], by_file[name] = source.text, source
        index.append(f"- {source.key}: {name}")
        rows.append(source.row)
    files = {"items.json": json.dumps(rows, ensure_ascii=False), **files}
    prompt = render_prompt(
        "ask", today=config.today_local().isoformat(), question=ask["question"],
        focus_item=focus or "없음", profile_json=profile_json_text(profile_repo.get_profile(ctx.me)),
        source_index="\n".join(index) if index else "없음")
    result = provider.run("ask", prompt, schema=load_schema("ask"), tier="smart", files=files)
    data = result.data
    citations = []
    for c in data["citations"]:
        source = by_file.get(c["file"])
        verified = source is not None and quote_in_text(c["quote"], source.full or source.text)
        title = url = None
        if source is not None and source.doc_of is not None:
            title, url = source.doc_of(c["quote"])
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
    with Ctx.for_member(member_id) as ctx:
        ask = chat_repo.claim_next_ask(ctx.me)
        if ask is None:
            return False
        try:
            answer = _answer(ctx, ask, provider or get_provider())
            chat_repo.finish_ask(ctx.me, ask["id"], answer=answer)
        except Exception as exc:
            log.exception("ask %s failed", ask["id"])
            chat_repo.finish_ask(ctx.me, ask["id"], error=f"답변을 만들지 못했습니다: {exc}")
        return True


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
