"""The chat: its page, sending a message (with files), a turn's state, 멈추기, applying what it proposed, and 물어보기
(a question answered from the sources).

docs/impl/41-assistant-chat.md"""

from __future__ import annotations

import logging
import urllib.parse
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from life.assistant.briefing import hub
from life.assistant.builder import plan as build_plan
from life.assistant.builder import engine, heal, stages
from life.assistant.chat import apply, ask, attach, page, waiting, worker
from life.assistant.chat import turn as chat_turn
from life.assistant.chat import repo as chat_repo
from life.core import registry
from life.core.context import Ctx
from life.core.web import server
from life.core.web.server import (as_dict, bad_request, error_page, json_error, me_db, member_of, policy_db, render,
                                  theme_of, values_of)
from life.tools.appkit import runner as app_runner
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec

log = logging.getLogger("life.web")
router = APIRouter()

MAX_QUESTION_CHARS = 2000


def _submit_question(question: str, item_id: int | None, member_id: int) -> int:
    return ask.submit_question(question, item_id, member_id)


def _submit_chat(message: str, member_id: int, skip_wait: bool = False) -> int:
    return chat_turn.submit_message(message, member_id, skip_wait=skip_wait)


@router.get("/chat")
def chat_home(request: Request, say: str | None = None, policy=Depends(policy_db), me=Depends(me_db)):
    seen = hub.gather(Ctx.of(request, me, policy))
    data = page.view(me, open_questions=len(waiting.of_reports(seen["all_reports"])))
    data.update(counts=seen["counts"], say=(say or "")[:200], frame_sandbox=app_screen.FRAME_SANDBOX)
    return server.page(request, "chat", data, tab="chat")


# ---- a proposed app: 만들기, its preview ----


@router.post("/api/chat/{turn_id}/plan/build")
def chat_plan_build(turn_id: int, me=Depends(me_db)):
    """만들기 on a 기획서 card: a new turn that makes the app the plan describes."""
    turn = chat_repo.get_chat_turn(me, turn_id)
    if turn is None or not ((turn.get("reply") or {}).get("build_plan")):
        return json_error(404, "그 기획서를 찾을 수 없어요.")
    if me.execute("SELECT 1 FROM chat_turns WHERE plan_turn=?", (turn_id,)).fetchone():
        return bad_request("이 기획서로는 이미 만들기 시작했어요.")
    new_id = chat_repo.create_chat_turn(me, build_plan.PLAN_CONFIRM, plan_turn=turn_id)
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
    about = ask.subjects(Ctx.of(request, me, policy), [item, *(a["item_id"] for a in asks)])
    # an app may show the page under its own tabs (정부 혜택); else it stands by itself
    framed = registry.frame("ask", request, me) or {"frame": None, "shell": {"tab": "chat"}}
    data = {"asks": asks, "subjects": about, "frame": framed["frame"],
            "focus": {"id": item, **about[item]} if item in about else None}
    return server.page(request, "ask", data, title="물어보기 · life", **framed["shell"])


@router.post("/api/ask")
def ask_create(request: Request, payload: Any = Body(default=None), policy=Depends(policy_db),
               me=Depends(me_db)):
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
        if item_id not in ask.subjects(Ctx.of(request, me, policy), [item_id]):
            return json_error(404, "그 항목을 찾을 수 없어요.")
    try:
        ask_id = _submit_question(question, item_id, member_of(request)["id"])
    except Exception as exc:  # noqa: BLE001
        log.warning("submit_question failed: %s", exc)
        return json_error(503, "질문 기능을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
    return {"id": ask_id}


@router.get("/api/ask/{ask_id}")
def ask_get(ask_id: int, me=Depends(me_db)):
    row = chat_repo.get_ask(me, ask_id)
    if row is None:
        return json_error(404, "그 질문을 찾을 수 없어요.")
    return row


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
        turn_id = await run_in_threadpool(chat_turn.submit_message, message, member_id, saved,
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
    row = chat_repo.get_chat_turn(me, turn_id)
    if row is None:
        return json_error(404, "그 대화를 찾을 수 없어요.")
    row["stage"] = stages.build_stage(row)
    return row


@router.post("/api/chat/{turn_id}/stop")
def chat_stop(turn_id: int, me=Depends(me_db)):
    """멈추기: a waiting or running turn ends now; the model call it is in is cut off."""
    if not worker.stop_turn(me, turn_id):
        if chat_repo.get_chat_turn(me, turn_id) is None:
            return json_error(404, "그 대화를 찾을 수 없어요.")
        return json_error(409, "이미 답이 끝난 대화예요.")
    return {"ok": True}


@router.post("/api/chat/{turn_id}/discard")
def chat_discard(turn_id: int, me=Depends(me_db)):
    """만들기 취소: the app a turn proposed, and its preview, are dropped."""
    try:
        dropped = apply.discard_build(me, turn_id)
    except KeyError:
        return json_error(404, "그 대화를 찾을 수 없어요.")
    except apply.ChatStateError as exc:
        return json_error(409, str(exc))
    return {"ok": True, "discarded": dropped}


@router.post("/api/chat/{turn_id}/apply")
def chat_apply(turn_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    """적용: what was ticked on a turn's card is done, once. Body {fields, questions, records, build,
    seed, finish, shared, actions: [{index, typed}]}; the answer says what was done, and for each
    action card whether it ran (`actions`: [{index, key, label, ok, error}])."""
    ticked = apply.ticked(payload)
    if ticked is None:
        return bad_request()
    try:
        result = apply.apply_turn(me, turn_id, **ticked)
    except KeyError:
        return json_error(404, "그 대화를 찾을 수 없어요.")
    except apply.ChatStateError as exc:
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


registry.on_startup(worker.requeue_stale)
registry.add_worker(heal.start, "app-heal")  # a stopped job: Claude Code tries to fix the app
registry.add_worker(engine.warm, "app-engine")  # its image, built in the background when wanted
registry.add_worker(ask.start_worker)
registry.add_worker(worker.start_worker)
