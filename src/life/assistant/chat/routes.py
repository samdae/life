"""The chat: its page, sending a message (with files), a turn's state, 멈추기, applying what it proposed, and 물어보기
(a question answered from the sources).

docs/impl/41-assistant-chat.md"""

from __future__ import annotations

import logging
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from life.apps.benefits import views as benefit_views
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.assistant.briefing import hub
from life.assistant.chat import ask, attach, chat
from life.assistant.chat import repo as chat_repo
from life.assistant.suggest import nudge
from life.core import family as family_repo
from life.core import registry
from life.core.db.conn import connect_family, connect_member
from life.core.profile import repo as profile_repo
from life.core.web.server import (as_dict, bad_request, error_page, json_error, me_db, member_of, policy_db, render,
                                  theme_of, values_of)
from life.tools.appkit import repo as app_repo
from life.tools.appkit import runner as app_runner
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec

log = logging.getLogger("life.web")
router = APIRouter()

MAX_QUESTION_CHARS = 2000
CHAT_TURNS_SHOWN = 20


def _submit_question(question: str, item_id: int | None, member_id: int) -> int:
    return ask.submit_question(question, item_id, member_id)


def _submit_chat(message: str, member_id: int, skip_wait: bool = False) -> int:
    return chat.submit_message(message, member_id, skip_wait=skip_wait)


@router.get("/chat")
def chat_home(request: Request, say: str | None = None, policy=Depends(policy_db), me=Depends(me_db)):
    turns = list(reversed(chat_repo.list_chat_turns(me, limit=CHAT_TURNS_SHOWN)))
    asks, app_names = {}, {}
    for turn in turns:
        for a in turn.get("attachments") or []:
            a["gone"] = attach.path_of(a) is None
        reply = turn.get("reply") or {}
        if reply.get("ask_id"):
            asks[reply["ask_id"]] = chat_repo.get_ask(me, reply["ask_id"])
        for made in ((turn.get("applied") or {}).get("app_id"), (turn.get("applied") or {}).get("finished")):
            if made and made not in app_names:
                row = app_repo.get_app(me, made)
                app_names[made] = row["name"] if row else ""
    stages = {t["id"]: chat.build_stage(t) for t in turns}
    build_steps = chat.BUILD_STEPS
    # a waiting turn that waits for an earlier unfinished one says so
    behind, pending = set(), False
    for t in turns:
        if t["status"] == "queued" and pending and not t.get("skip_wait"):
            behind.add(t["id"])
        pending = pending or t["status"] in ("queued", "running")
    nudges_before, nudges_after = _chat_nudges(me, turns)
    plans_built = {t["plan_turn"] for t in turns if t.get("plan_turn")}
    return render(request, "chat.html", tab="chat", turns=turns, asks=asks, app_names=app_names,
                  nudges_before=nudges_before, nudges_after=nudges_after, plans_built=plans_built,
                  stages=stages, behind=behind, build_steps=build_steps,
                  counts=hub.build(policy, me)["counts"], profile_empty=not profile_repo.get_profile(me),
                  open_questions=len(benefit_repo.list_questions(me, status="open")),
                  family_size=len(family_repo.list_members(me)), say=(say or "")[:200])


def _chat_nudges(me, turns: list[dict]) -> tuple[dict[int, list[dict]], list[dict]]:
    """The assistant's messages among the chat's turns, by time (each before the first turn
    sent after it), from the first turn shown (or the last 14 days); they count as seen."""
    since = turns[0]["created_at"] if turns else (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    shown = list(reversed(nudge.list_nudges(me, since=since, limit=30)))
    before: dict[int, list[dict]] = {}
    after: list[dict] = []
    for n in shown:
        turn = next((t for t in turns if t["created_at"] > n["created_at"]), None)
        if turn is None:
            after.append(n)
        else:
            before.setdefault(turn["id"], []).append(n)
    nudge.mark_seen(me, [n["id"] for n in shown if not n["seen_at"]])
    return before, after


# ---- a proposed app: 만들기, its preview ----


@router.post("/api/chat/{turn_id}/plan/build")
def chat_plan_build(turn_id: int, me=Depends(me_db)):
    """만들기 on a 기획서 card: a new turn that makes the app the plan describes."""
    turn = chat_repo.get_chat_turn(me, turn_id)
    if turn is None or not ((turn.get("reply") or {}).get("build_plan")):
        return json_error(404, "그 기획서를 찾을 수 없어요.")
    if me.execute("SELECT 1 FROM chat_turns WHERE plan_turn=?", (turn_id,)).fetchone():
        return bad_request("이 기획서로는 이미 만들기 시작했어요.")
    new_id = chat_repo.create_chat_turn(me, chat.PLAN_CONFIRM, plan_turn=turn_id)
    return {"ok": True, "turn_id": new_id}


@router.post("/api/chat/{turn_id}/call/{func}")
def chat_preview_call(request: Request, turn_id: int, func: str, payload: Any = Body(default=None),
                      me=Depends(me_db)):
    """life.call in a build preview: a test run of the proposed code (records in memory, no pushes)."""
    turn = chat_repo.get_chat_turn(me, turn_id)
    build = ((turn or {}).get("reply") or {}).get("build") or {}
    if not build.get("code"):
        return json_error(404, "미리 돌려 볼 앱 코드가 없어요.")
    args = (as_dict(payload) or {}).get("args") or {}
    result = app_runner.run({"name": build["spec"]["name"], "spec": build["spec"]}, func,
                            member_id=member_of(request)["id"], args=args if isinstance(args, dict) else {},
                            test=True, code=build["code"], seed=build.get("seed"))
    if not result.get("ok"):
        return json_error(500, result.get("error") or "기능을 실행하지 못했어요.")
    return {"ok": True, "result": result.get("result")}


@router.get("/chat/{turn_id}/frame")
def chat_frame(turn_id: int, request: Request, me=Depends(me_db)):
    turn = chat_repo.get_chat_turn(me, turn_id)
    build = ((turn or {}).get("reply") or {}).get("build") or {}
    if not build.get("screen"):
        return error_page(request, 404, "미리 볼 화면이 없어요.")
    return app_screen.frame_response(build["spec"], build["screen"], preview=True, theme=theme_of(request))


# ---- 물어보기 ----


@router.get("/ask")
def ask_page(request: Request, item: int | None = None, policy=Depends(policy_db),
             me=Depends(me_db)):
    asks = chat_repo.list_asks(me, limit=30)
    titles: dict[int, str] = {}
    for ask in asks:
        iid = ask.get("item_id")
        if iid and iid not in titles:
            row = policy_repo.get_item(policy, iid)
            titles[iid] = row["title"] if row else ""
    focus = policy_repo.get_item(policy, item) if item else None
    return benefit_views.sys_page(request, "ask.html", me, "ask", asks=asks, titles=titles, focus=focus)


@router.post("/api/ask")
def ask_create(request: Request, payload: Any = Body(default=None), policy=Depends(policy_db)):
    data = as_dict(payload)
    if data is None:
        return bad_request()
    question = data.get("question")
    if not isinstance(question, str) or not question.strip():
        return bad_request("질문을 입력해 주세요.")
    question = question.strip()
    if len(question) > MAX_QUESTION_CHARS:
        return bad_request(f"질문은 {MAX_QUESTION_CHARS}자 이내로 적어 주세요.")
    item_id = data.get("item_id")
    if item_id is not None:
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return bad_request()
        if policy_repo.get_item(policy, item_id) is None:
            return json_error(404, "그 항목을 찾을 수 없어요.")
    try:
        ask_id = _submit_question(question, item_id, member_of(request)["id"])
    except Exception as exc:  # noqa: BLE001
        log.warning("submit_question failed: %s", exc)
        return json_error(503, "질문 기능을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
    return {"id": ask_id}


@router.get("/api/ask/{ask_id}")
def ask_get(ask_id: int, me=Depends(me_db)):
    ask = chat_repo.get_ask(me, ask_id)
    if ask is None:
        return json_error(404, "그 질문을 찾을 수 없어요.")
    return ask


# ---- chat ----


@router.post("/api/chat")
def chat_create(request: Request, payload: Any = Body(default=None)):
    data = as_dict(payload)
    message = data.get("message") if data else None
    if not isinstance(message, str) or not message.strip():
        return bad_request("하고 싶은 말을 적어 주세요.")
    message = message.strip()
    if len(message) > MAX_QUESTION_CHARS:
        return bad_request(f"{MAX_QUESTION_CHARS}자 이내로 적어 주세요.")
    now = data.get("now", False)  # 지금 보내기: answered without waiting for the turns before it
    if not isinstance(now, bool):
        return bad_request()
    try:
        turn_id = _submit_chat(message, member_of(request)["id"], now)
    except Exception as exc:  # noqa: BLE001
        log.warning("submit chat failed: %s", exc)
        return json_error(503, "채팅을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
    return {"id": turn_id}


@router.post("/api/chat/files")
async def chat_create_with_files(request: Request):
    """A message with photos or documents (multipart: `message`, `files`). The files are
    checked and read before the turn is queued; a refused one leaves nothing behind."""
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = 0
    if length > attach.MAX_TOTAL_BYTES + 1024 * 1024:
        return json_error(413, f"한 번에 올리는 파일은 모두 합쳐 {attach.MAX_TOTAL_BYTES // 1024 // 1024}MB까지예요.")
    try:
        form = await request.form(max_files=attach.MAX_FILES + 1, max_fields=10)
    except Exception:  # noqa: BLE001 - a broken or too large form
        return bad_request("파일을 받지 못했어요. 다시 올려 주세요.")
    try:
        message = form.get("message")
        message = message.strip() if isinstance(message, str) else ""
        now = form.get("now") == "1"
        uploads = [f for f in form.getlist("files") if hasattr(f, "read")]
        if len(message) > MAX_QUESTION_CHARS:
            return bad_request(f"{MAX_QUESTION_CHARS}자 이내로 적어 주세요.")
        if not uploads:
            return bad_request("올릴 파일을 골라 주세요.")
        files = [(f.filename, await f.read()) for f in uploads]
    finally:
        await form.close()
    member_id = member_of(request)["id"]
    try:
        saved = await run_in_threadpool(attach.save, member_id, files)
    except attach.AttachmentError as exc:
        return bad_request(str(exc))
    try:
        turn_id = await run_in_threadpool(chat.submit_message, message, member_id, saved,
                                          skip_wait=now)
    except Exception as exc:  # noqa: BLE001
        log.warning("submit chat with files failed: %s", exc)
        return json_error(503, "채팅을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
    return {"id": turn_id, "files": len(saved)}


@router.get("/api/chat/{turn_id}/files/{n}")
def chat_file(turn_id: int, n: int, me=Depends(me_db)):
    """A file sent with one of the member's own turns. Photos and PDFs open in the browser,
    other documents download."""
    turn = chat_repo.get_chat_turn(me, turn_id)
    found = next((a for a in (turn or {}).get("attachments") or [] if a.get("n") == n), None)
    if found is None:
        return json_error(404, "그 파일을 찾을 수 없어요.")
    path = attach.path_of(found)
    if path is None:
        return json_error(404, f"보관 기간({attach.KEEP_DAYS}일)이 지나 지운 파일이에요.")
    inline = found.get("kind") == "image" or found.get("format") == "pdf"
    quoted = urllib.parse.quote(found.get("name") or "file")
    return FileResponse(path, media_type=attach.mime_of(found), headers={
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quoted}",
        "Cache-Control": "private, max-age=86400"})


@router.get("/api/chat/{turn_id}")
def chat_get(turn_id: int, me=Depends(me_db)):
    turn = chat_repo.get_chat_turn(me, turn_id)
    if turn is None:
        return json_error(404, "그 대화를 찾을 수 없어요.")
    turn["stage"] = chat.build_stage(turn)
    return turn


@router.post("/api/chat/{turn_id}/stop")
def chat_stop(turn_id: int, me=Depends(me_db)):
    """멈추기: a waiting or running turn ends now; the model call it is in is cut off."""
    if not chat.stop_turn(me, turn_id):
        turn = chat_repo.get_chat_turn(me, turn_id)
        if turn is None:
            return json_error(404, "그 대화를 찾을 수 없어요.")
        return json_error(409, "이미 답이 끝난 대화예요.")
    return {"ok": True}


@router.post("/api/chat/{turn_id}/discard")
def chat_discard(turn_id: int, me=Depends(me_db)):
    """만들기 취소: the app a turn proposed, and its preview, are dropped."""
    try:
        dropped = chat.discard_build(me, turn_id)
    except KeyError:
        return json_error(404, "그 대화를 찾을 수 없어요.")
    except chat.ChatStateError as exc:
        return json_error(409, str(exc))
    return {"ok": True, "discarded": dropped}


@router.post("/api/chat/{turn_id}/apply")
def chat_apply(turn_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    if data is None:
        return bad_request()
    keys, questions, records = data.get("fields", []), data.get("questions", []), data.get("records", [])
    build, seed, finish = data.get("build", False), data.get("seed", True), data.get("finish", False)
    shared = data.get("shared")
    if (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
            or not isinstance(questions, list) or not isinstance(records, list)
            or any(isinstance(q, bool) or not isinstance(q, int) for q in questions)
            or any(isinstance(r, bool) or not isinstance(r, int) for r in records)
            or not isinstance(build, bool) or not isinstance(seed, bool) or not isinstance(finish, bool)
            or not (shared is None or isinstance(shared, bool))):
        return bad_request()
    try:
        result = chat.apply_turn(me, turn_id, field_keys=keys, question_ids=questions,
                                 record_indexes=records, build=build, seed=seed, finish=finish,
                                 shared=shared)
    except KeyError:
        return json_error(404, "그 대화를 찾을 수 없어요.")
    except chat.ChatStateError as exc:
        return json_error(409, str(exc))
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"ok": True, **result}


@router.post("/api/chat/{turn_id}/check")
def chat_check(turn_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    """Values checked against a proposed app's spec, for its preview (nothing is stored)."""
    turn = chat_repo.get_chat_turn(me, turn_id)
    build = ((turn or {}).get("reply") or {}).get("build")
    if not build:
        return json_error(404, "그 미리보기를 찾을 수 없어요.")
    data = as_dict(payload)
    values = values_of(payload)
    if values is None:
        return bad_request()
    try:
        clean = app_spec.clean_record(build["spec"], data.get("collection"), values)
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"values": clean}


def _requeue_stale() -> None:
    """The workers live in this process, so a question or chat turn still marked as running at
    start-up belongs to a server that is gone."""
    family = connect_family()
    try:
        chat_repo.requeue_stale_chat_turns(family, older_than_minutes=0)
        members = family_repo.list_members(family)
    finally:
        family.close()
    for m in members:
        me = connect_member(m["id"])
        try:
            chat_repo.requeue_stale_asks(me, older_than_minutes=0)
        finally:
            me.close()


registry.on_startup(_requeue_stale)
registry.add_worker(ask.start_worker)
registry.add_worker(chat.start_worker)
