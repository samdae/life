"""One turn of the chat, from the member's message to the reply that is kept.
docs/impl/41-assistant-chat.md

One message, one model call (`chat`, mid). The answer carries everything the message asked for at
once: a reply, profile values and answers to open questions (each with the member's own words as its
quote), a question for the ask worker, a screen to open, records for the member's apps, a project
to finish, a lookup, a request to make or change an app, which goes on to the builder
(life.assistant.builder), and the other things life can do (cards.py: life.core.actions). What
comes back is checked (clean.py, cards.py, life.core.profile.text) and kept as proposals: nothing
changes until the member applies them (apply.py).
"""

from __future__ import annotations

import logging

from life.assistant.builder import make, plan
from life.assistant.builder import session as engine_session
from life.assistant.chat import attach, cards, clean, lookup, material, waiting
from life.assistant.chat import repo as chat_repo
from life.core import config, registry
from life.core.context import Ctx
from life.core.db import conn as db_conn
from life.core.llm import cancel
from life.core.llm.provider import LLMCancelled, LLMProvider, load_schema, render_prompt
from life.core.profile import repo as profile_repo
from life.core.profile.text import clean_values, dictionary_text, profile_lines
from life.tools.appkit import finish as app_finish
from life.tools.appkit import repo as app_repo
from life.tools.appkit.describe import apps_text

log = logging.getLogger("life.pipeline")

MAX_MESSAGE_CHARS = 2000
PROGRESS_FINISH = "프로젝트를 정리하는 중이에요."
LOOKUP_FAILED = "기록을 찾다가 문제가 생겼어요. 잠시 뒤에 다시 물어봐 주세요."
NO_PLAN = "기획서를 찾지 못했어요. 다시 말해 주세요."


def submit_message(message: str, member_id: int = db_conn.OWNER_ID,
                   attachments: list[dict] | None = None, *, skip_wait: bool = False) -> int:
    conn = db_conn.connect_member(member_id)
    try:
        return chat_repo.create_chat_turn(conn, message, attachments, skip_wait=skip_wait)
    finally:
        conn.close()


def empty_reply(reply: str) -> dict:
    """A reply with words only: every key a kept reply has."""
    return {"reply": reply, "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
            "build": None, "build_error": None, "build_questions": None, "build_plan": None,
            "finish": None, "finish_error": None, "lookup": None, "actions": [], "action_errors": []}


def _progress(me_conn, turn_id: int):
    """What a long step calls to say where it is: the text goes on the waiting turn."""
    return lambda text: chat_repo.set_chat_progress(me_conn, turn_id, text)


def build_from_plan(me_conn, turn: dict, provider: LLMProvider) -> dict:
    """만들기 on a 기획서 card: make the app the plan describes (no chat call)."""
    source = chat_repo.get_chat_turn(me_conn, turn["plan_turn"])
    card = ((source or {}).get("reply") or {}).get("build_plan")
    if not card:
        return empty_reply(NO_PLAN)
    history = material.history(material.earlier_turns(me_conn, turn["id"]))
    if card.get("engine") == engine_session.ENGINE:  # a 기획서 of Claude Code: its session goes on
        made = engine_session.from_plan(me_conn, card, progress=_progress(me_conn, turn["id"]))
    else:
        made = make.from_plan(me_conn, card, history, provider, progress=_progress(me_conn, turn["id"]))
    out = empty_reply(made["reply"])
    out["build"] = made["build"]
    out["build_questions"] = made.get("questions")
    out["build_error"] = made.get("error")
    return out


def _finish(me_conn, turn_id: int, app: dict, message: str, profile: dict, provider: LLMProvider) -> dict:
    """The summary of a project the owner is finishing (life.tools.appkit.finish). Nothing is stored
    until the owner applies it."""
    chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_FINISH)
    return app_finish.draft(me_conn, app, message, profile, provider)


def _said_first(me_conn, earlier: list[dict]) -> str:
    """What the assistant said first (life.assistant.suggest.nudge), so "응, 해 줘" has something to
    go on."""
    try:
        from life.assistant.suggest import nudge

        return nudge.history_text(me_conn, earlier[0]["created_at"] if earlier else None)
    except Exception as exc:  # noqa: BLE001 - the chat answers without it
        log.warning("chat: assistant messages unavailable: %s", exc)
        return ""


def reply_to(me_conn, turn: dict, provider: LLMProvider) -> dict:
    """The reply to keep for a turn."""
    if turn.get("plan_turn"):
        return build_from_plan(me_conn, turn, provider)
    with cards.ctx_of(me_conn, turn.get("member_id")) as ctx:  # who may do what: the catalog and the cards
        return _answer(ctx, turn, provider)


def _answer(ctx: Ctx, turn: dict, provider: LLMProvider) -> dict:
    me_conn = ctx.me
    profile = profile_repo.get_profile(me_conn)
    earlier = material.earlier_turns(me_conn, turn["id"])
    active = app_repo.list_apps(me_conn, status="active")
    apps = {a["id"]: a for a in active}
    records = {a["id"]: app_repo.list_records(me_conn, a["id"]) for a in active}
    history = material.history(earlier)
    said_first = _said_first(me_conn, earlier)
    if said_first:
        history = said_first if history == "없음" else said_first + "\n" + history
    files = turn.get("attachments") or []
    images = attach.image_paths(files)
    photos = bool(images)
    # the documents' text counts as the member's words: a quote from a sent bill is checked
    said = "\n".join([t["message"] for t in earlier] + [turn["message"], attach.words_of(files)])
    reports = registry.reports(ctx)  # what the apps tell: their open questions, their own lines
    questions = waiting.of_reports(reports)
    prompt = render_prompt(
        "chat", today=config.today_local().isoformat(), dictionary=dictionary_text(),
        profile_lines=profile_lines(profile), wanted=material.wanted(questions, profile),
        apps=apps_text(active, records),
        past_apps=material.past_apps_text(me_conn, app_repo.list_apps(me_conn, status="archived", deleted=None), said),
        app_notes=material.app_notes(reports), coming=material.coming_text(ctx, reports),
        targets=material.targets_text(),
        actions=cards.catalog_text(ctx), history=history,
        message=turn["message"] or "(글 없이 파일만 보냄)", attachments=attach.prompt_text(files))
    extra = {"images": images} if images else {}
    data = provider.run("chat", prompt, schema=load_schema("chat"), tier="normal", **extra).data
    cancel.check()  # stopped during the call: no ask, lookup or build after it
    reply = (data.get("reply") or "").strip() or "알려 주셔서 고마워요."

    ask_id = None
    ask = (data.get("ask") or "").strip() if isinstance(data.get("ask"), str) else ""
    if ask:
        ask_id = chat_repo.create_ask(me_conn, ask[:MAX_MESSAGE_CHARS])

    # A question the prompt's records cannot answer: search every record of every app the member
    # sees (wider and wider), and let the lookup's answer stand for the chat's "찾아볼게요".
    found = None
    wanted = lookup.clean_request(data.get("lookup"))
    if wanted is not None:
        chat_repo.set_chat_progress(me_conn, turn["id"], lookup.PROGRESS_SEARCH)
        try:
            done = lookup.run(me_conn, wanted, question=turn["message"], history=history, provider=provider,
                              progress=_progress(me_conn, turn["id"]))
            reply = done.pop("reply")
            found = done
        except LLMCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the rest of the turn still stands
            log.warning("chat: lookup failed: %s", exc)
            reply = LOOKUP_FAILED

    build = build_error = build_questions = build_plan = None
    req = data.get("build")
    if isinstance(req, dict) and isinstance(req.get("request"), str) and req["request"].strip():
        target = req.get("app_id")
        app = apps.get(target) if target is not None else None
        if target is not None and app is None:
            build_error = "고칠 앱을 찾지 못했어요."
        else:
            # A new app: a few rounds of questions, then a 기획서; "이대로 만들어 줘" skips the
            # questions, and a request after a 기획서 changes the plan without asking again.
            replies = [t.get("reply") for t in earlier]
            ask_first, round_no = plan.may_ask(app, replies, turn["message"])
            try:
                if engine_session.wanted(app, replies, turn["message"]):  # Claude Code, in a container (builder/session.py)
                    done = engine_session.for_request(me_conn, req["request"].strip(), app, history, turn["message"],
                                                      replies, progress=_progress(me_conn, turn["id"]))
                else:
                    done = make.for_request(me_conn, req["request"].strip(), app, history, ask_first, provider,
                                            round_no=round_no, progress=_progress(me_conn, turn["id"]))
                build, build_questions, build_error = done["build"], done["questions"], done["error"]
                build_plan = done["plan"]
                build_reply = done["reply"]
            except LLMCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - the rest of the turn still stands
                log.warning("chat: build call failed: %s", exc)
                build_error = "설계도를 만들지 못했어요. 잠시 뒤에 다시 말해 주세요."
                build_reply = ""
            if build_reply:
                reply = f"{reply}\n\n{build_reply}"

    finish = finish_error = None
    target = data.get("finish")
    if isinstance(target, int) and not isinstance(target, bool):
        if target not in apps:
            finish_error = "마무리할 앱을 찾지 못했어요."
        else:
            try:
                finish = _finish(me_conn, turn["id"], apps[target], turn["message"], profile, provider)
            except LLMCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - the rest of the turn still stands
                log.warning("chat: finish call failed: %s", exc)
                finish_error = "정리하지 못했어요. 잠시 뒤에 다시 말해 주세요."

    # The values the finish found join the chat's own; for the same field the finish's wins (it
    # read the whole project).
    values = {v["field"]: v for v in clean_values(data, profile, said, photos)}
    values.update({v["field"]: v for v in (finish or {}).pop("values", None) or []})
    action_cards, action_errors = cards.from_picks(ctx, data.get("actions") or [])
    return {"reply": reply, "values": list(values.values()),
            "answers": clean.answers(data, questions, said, photos), "ask_id": ask_id,
            "open": clean.open_target(data.get("open"), material.targets(), apps),
            "records": clean.records(data, apps, said, me_conn, photos),
            "build": build, "build_error": build_error, "build_questions": build_questions,
            "build_plan": build_plan,
            "finish": finish, "finish_error": finish_error, "lookup": found,
            "actions": action_cards, "action_errors": action_errors}
