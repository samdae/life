"""The design call of a build: a few rounds of questions with real choices, then the 기획서 (plan) of a
new app, or the settled design of a change. docs/impl/42-assistant-builder.md

One model call (`build`, smart) reads the request and answers with questions, or with a spec, starter
records, a brief for the screen and one for the server code. A new app is asked about for up to
MAX_ROUNDS turns in a row; "이대로 만들어 줘" skips the questions, and a request right after a 기획서
changes that plan without asking again. A change to an app is never asked about.
"""

from __future__ import annotations

import json
from typing import Any

from life.assistant.builder import material
from life.core import config
from life.core import family as family_repo
from life.core.db import util as db_util
from life.core.llm.provider import LLMProvider, load_schema, render_prompt
from life.core.profile import fields
from life.tools.appkit import spec as app_spec

MAX_QUESTIONS = 4
MAX_ROUNDS = 3  # rounds of questions before a new app's 기획서
SKIP_QUESTIONS = "이대로 만들어 줘"
PLAN_CONFIRM = "기획서대로 만들어 줘"  # the message of the turn that 만들기 on a 기획서 card starts
TOOLKIT_SHORT_CHARS = 3000


def family_text(me_conn) -> str:
    """Who is in the family and who is talking, for the build prompt's shared choice."""
    members = family_repo.list_members(me_conn)
    me = db_util.member_of(me_conn)
    if len(members) <= 1:
        return "가족 1명. 혼자 쓰는 life다."
    names = ", ".join(m["name"] for m in members)
    talking = next((m["name"] for m in members if m["id"] == me), "")
    return f"가족 {len(members)}명: {names}. 지금 요청한 사람: {talking}."


def money_fields_text() -> str:
    return "\n".join(f"- {f.key}: {f.label}" for f in fields.INPUT_FIELDS if f.type == "money")


def clean_questions(raw: Any) -> list[dict]:
    out: list[dict] = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict):
            continue
        text = (q.get("text") or "").strip() if isinstance(q.get("text"), str) else ""
        kind = q.get("kind")
        if not text or len(text) > 100 or kind not in ("multi", "single", "text"):
            continue
        options: list[str] = []
        if kind != "text":
            for o in q.get("options") or []:
                o = o.strip() if isinstance(o, str) else ""
                if o and len(o) <= 40 and o not in options:
                    options.append(o)
            if len(options) < 2:
                continue
        out.append({"text": text, "kind": kind, "options": options[:8]})
        if len(out) >= MAX_QUESTIONS:
            break
    return out


def rounds_asked(replies: list[dict]) -> tuple[int, bool]:
    """(rounds of questions asked in a row just before, whether a 기획서 came after the last request).
    `replies`: what the turns before kept, oldest first: a build under `build`, a plan under
    `build_plan`, questions under `build_questions`."""
    rounds = 0
    for r in reversed(replies):
        r = r or {}
        if r.get("build_plan") or r.get("build"):
            return rounds, bool(r.get("build_plan"))
        if not r.get("build_questions"):
            break
        rounds += 1
    return rounds, False


def may_ask(app: dict | None, replies: list[dict], message: str) -> tuple[bool, int]:
    """(whether this request may be answered with questions, which round it is). Only a new app is
    asked about: up to MAX_ROUNDS rounds, not after its 기획서, not when the member says to go on."""
    rounds, planned = rounds_asked(replies)
    ask = (app is None and rounds < MAX_ROUNDS and not planned
           and SKIP_QUESTIONS not in message.replace("줘요", "줘"))
    return ask, rounds + 1


def design(me_conn, request: str, app: dict | None, history: str, ask: bool, provider: LLMProvider, *,
           round_no: int = 1) -> dict:
    """The `build` call: {reply, questions, error, design}. `questions` (when `ask` and the model has
    some) is {request, questions, round, rounds}; `error` is why the spec does not pass; else `design`
    is {spec, seed, brief, code_brief, shared, features}."""
    prompt = render_prompt(
        "build", today=config.today_local().isoformat(), request=request,
        current_spec=json.dumps(app["spec"], ensure_ascii=False) if app else "없음",
        money_fields=money_fields_text(), history=history, may_ask="예" if ask else "아니오",
        round=str(round_no), max_rounds=str(MAX_ROUNDS), family=family_text(me_conn),
        toolkit_short=material.toolkit_text().split("## 도구", 1)[0][:TOOLKIT_SHORT_CHARS])
    data = provider.run("build", prompt, schema=load_schema("build"), tier="smart").data
    out: dict[str, Any] = {"reply": (data.get("reply") or "").strip(), "questions": None, "error": None,
                           "design": None}
    questions = clean_questions(data.get("questions")) if ask else []
    if questions:
        out["questions"] = {"request": request, "questions": questions, "round": round_no, "rounds": MAX_ROUNDS}
        return out
    try:
        spec = app_spec.validate_spec(data.get("spec"))
    except app_spec.SpecError as exc:
        out["error"] = str(exc)
        return out
    seed = app_spec.clean_seed(spec, data.get("seed"))
    brief = (data.get("screen_brief") or "").strip()
    code_brief = (data.get("code_brief") or "").strip() if isinstance(data.get("code_brief"), str) else ""
    # a change never moves an app between private and shared: the member does that from the app's menu
    shared = (data.get("shared") is True and len(family_repo.list_members(me_conn)) > 1) if app is None else app["shared"]
    features = [f.strip()[:80] for f in data.get("features") or [] if isinstance(f, str) and f.strip()][:12]
    out["design"] = {"spec": spec, "seed": seed, "brief": brief, "code_brief": code_brief, "shared": shared,
                     "features": features}
    return out


def card(request: str, settled: dict) -> dict:
    """The 기획서 of a new app as the caller keeps it: what 만들기 later makes (make.from_plan)."""
    spec = settled["spec"]
    return {"request": request, "spec": spec, "summary": app_spec.describe(spec), "features": settled["features"],
            "seed": settled["seed"], "brief": settled["brief"], "code_brief": settled["code_brief"],
            "shared": settled["shared"]}
