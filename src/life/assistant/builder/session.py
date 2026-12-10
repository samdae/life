"""Making and changing an app with Claude Code: the questions, the plan, the build, and life's own check.
docs/impl/42-assistant-builder.md section 10

The same shapes as the classic builder (make.py), so the chat's cards, its preview and apply stay as
they are: `for_request -> {build, plan, questions, error, reply}`, `from_plan -> {build, questions,
error, reply}`. Each card this module makes carries `engine` ("claude-code"), `session` (Claude Code's
session id) and `draft` (the folder with the app's files), so the member's next message (answers to
its questions, what to change in its plan) resumes the same session, in a new container.

A new app: plan mode first (it may look at sites, ask in rounds through AskUserQuestion, and shows its
plan through ExitPlanMode with a JSON block: the spec, the features, shared); 만들기 resumes it in
build mode. A change: build mode right away, in the app's own session when it has one (dev.json in the
app's folder, kept when the build is applied). What it says it did is not trusted: `check` reads the
draft's files and runs the same checks and test runs as the classic builder; what fails goes back to
the session (up to MAX_FIXES times) before the member sees the preview."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from life.assistant.builder import code as build_code
from life.assistant.builder import engine, material, plan, stages
from life.assistant.builder.make import MADE_WITH_FAILED_TESTS, dropped
from life.core import config
from life.core.db import conn as db_conn
from life.core.db import util as db_util
from life.core import family as family_repo
from life.tools.appkit import code as app_code
from life.tools.appkit import repo as app_repo
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec

log = logging.getLogger("life.pipeline")

ENGINE = "claude-code"
MAX_FIXES = 2  # life's check found something: back to the session, this many times
PLAN_TRIES = 2  # the plan's JSON block is missing or wrong: asked again, this many times
LOOK_BACK = 6  # turns looked back for a card of the engine still open
SESSION_FILE = "dev.json"  # in the app's folder: the session that made it
REPORT_CHARS = 1500

APPEND = "너는 life의 앱 만들기 도우미다. ~/.claude/CLAUDE.md와 life-app 스킬을 따른다."
GO_BUILD = ("기획서가 승인됐어요. life-app 스킬의 '만들기 차례'대로 /work/app에 파일을 만들고, 함수는 "
            "python -m life_app.trial로 하나씩 시험한 뒤 짧게 보고해 주세요.")
GO_FIX = "life가 확인해 보니 고칠 것이 있어요.\n\n{problem}\n\n고친 뒤 trial로 다시 확인하고 짧게 보고해 주세요."
NO_MORE_QUESTIONS = "\n\n(더 묻지 말고 지금까지 들은 것으로 계획을 세워 ExitPlanMode로 보여 주세요.)"
PLAN_AGAIN = ("계획 맨 끝의 JSON 블록({{\"spec\", \"features\", \"shared\"}})이 없거나 틀렸어요: {error}\n"
              "spec.md의 규칙대로 고쳐서 ExitPlanMode로 다시 보여 주세요.")
PLAN_READY = "이렇게 만들게요. 기획서를 보고 만들기를 누르거나 고칠 점을 말해 주세요."
ASKING = "몇 가지 여쭤볼게요."
MADE = "만들었어요. 미리보기를 보고 \"이대로 만들기\"를 누르면 앱이 생겨요."
CHANGED = "고쳤어요. 미리보기를 보고 \"이대로 만들기\"를 누르면 바뀌어요."


# ---- what the talk left open -------------------------------------------------------------------------

def open_card(replies: list[dict], app_id: int | None) -> dict | None:
    """The engine's questions or plan the talk left open for this app (None: a new one), looking back a
    few turns and stopping at a build. `replies` are the earlier turns' kept replies, oldest first."""
    for r in list(reversed(replies))[:LOOK_BACK]:
        r = r or {}
        if r.get("build"):
            return None
        for key in ("build_questions", "build_plan"):
            card = r.get(key)
            if (isinstance(card, dict) and card.get("engine") == ENGINE and card.get("session")
                    and card.get("draft") and card.get("app_id") == app_id):
                return card
    return None


def continues(card: dict, message: str) -> bool:
    """Whether the member's message goes on with an open card: its questions are answered by whatever
    comes next; a plan only by words about it (its 고칠 점 말하기, or the app's name)."""
    if "spec" not in card:
        return True
    name = (card.get("spec") or {}).get("name") or ""
    return "기획서" in message or bool(name and name in message)


def rounds_asked(replies: list[dict]) -> int:
    rounds = 0
    for r in reversed(replies):
        card = (r or {}).get("build_questions")
        if not (isinstance(card, dict) and card.get("engine") == ENGINE):
            break
        rounds += 1
    return rounds


def wanted(app: dict | None, replies: list[dict], message: str) -> bool:
    """Whether this request goes to Claude Code: it can run now, or a session of it waits for this message."""
    card = open_card(replies, app["id"] if app else None)
    return engine.use_engine() or (card is not None and continues(card, message))


# ---- the app's session ----------------------------------------------------------------------------------

def app_session(app_id: int) -> str | None:
    path = app_code.app_dir(app_id) / SESSION_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("session") if data.get("engine") == ENGINE else None


def remember(app_id: int, build: dict) -> None:
    """Keep the session that made the build applied to an app: a later change or fix resumes it."""
    if build.get("engine") != ENGINE or not build.get("session"):
        return
    path = app_code.app_dir(app_id) / SESSION_FILE
    path.write_text(json.dumps({"engine": ENGINE, "session": build["session"], "draft": build.get("draft")},
                               ensure_ascii=False), encoding="utf-8")


# ---- prompts ---------------------------------------------------------------------------------------------

def _first_prompt(me_conn, request: str, history: str) -> str:
    return (f"새 앱 요청: {request}\n\n오늘: {config.today_local().isoformat()}\n{plan.family_text(me_conn)}\n\n"
            f"프로필 금액 칸(설계도 links에 쓸 수 있는 것):\n{plan.money_fields_text()}\n\n앞 대화:\n{history}\n\n"
            "life-app 스킬을 읽고 이 앱을 계획해 주세요.")


def _change_prompt(me_conn, request: str, app: dict, history: str) -> str:
    records = app_repo.list_records(me_conn, app["id"])
    files = "spec.json, screen.html" + (", app.py" if app_code.read_code(app["id"]) else "")
    return (f"고칠 앱: {app['spec']['name']} (지금 파일: /work/app의 {files})\n요청: {request}\n\n"
            f"오늘: {config.today_local().isoformat()}\n\n지금 기록 일부:\n{material.data_sample([], records)}\n\n"
            f"앞 대화:\n{history}\n\nlife-app 스킬의 '만들기 차례'대로 고쳐 주세요. 이미 있는 묶음·칸의 key는 "
            "바꾸지 마세요. 요청이 애매하면 AskUserQuestion으로 물어도 돼요.")


def _fill(folder: Path, app: dict) -> None:
    """A draft of an app as it is now."""
    (folder / "spec.json").write_text(json.dumps(app["spec"], ensure_ascii=False, indent=1), encoding="utf-8")
    if app.get("screen_html"):
        (folder / "screen.html").write_text(app["screen_html"], encoding="utf-8")
    code = app_code.read_code(app["id"])
    if code:
        (folder / "app.py").write_text(code, encoding="utf-8")


def _turn(draft: str, prompt: str, mode: str, session: str | None, progress: stages.Progress, stage: str,
          *, fresh: str | None = None) -> dict:
    """One turn; when resuming fails (the session is gone), once more from the start with `fresh`."""
    progress(stage)
    out = engine.run_turn(draft, prompt=prompt, mode=mode, session=session, append=APPEND,
                          progress=stages.with_detail(progress, stage))
    gone = re.search(r"conversation|session", out["error"] or "", re.I)  # "No conversation found ..."
    if out["error"] and session and fresh and gone:
        log.warning("builder: resuming %s failed (%s); starting again", session, out["error"][:200])
        out = engine.run_turn(draft, prompt=fresh, mode=mode, session=None, append=APPEND,
                              progress=stages.with_detail(progress, stage))
    return out


# ---- what a turn came to -------------------------------------------------------------------------------

def questions_of(raw: Any) -> list[dict]:
    """AskUserQuestion's questions as the chat's question card has them."""
    out = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict):
            continue
        options: list[str] = []
        for o in q.get("options") or []:
            label = (o.get("label") if isinstance(o, dict) else o)
            label = label.strip()[:40] if isinstance(label, str) else ""
            if label and label not in options:
                options.append(label)
        kind = "multi" if q.get("multiSelect") else "single"
        if len(options) < 2:
            kind, options = "text", []
        out.append({"text": str(q.get("question") or "").strip()[:100], "kind": kind, "options": options})
    return plan.clean_questions(out)


def plan_of(me_conn, text: str) -> dict:
    """The settled design in a plan's JSON block: {spec, seed, brief, code_brief, shared, features}.
    ValueError says what is wrong with it."""
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", text or "", re.S)
    if not blocks:
        raise ValueError("JSON 블록이 없어요.")
    try:
        data = json.loads(blocks[-1])
    except ValueError as exc:
        raise ValueError(f"JSON을 읽지 못했어요: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("JSON 블록이 객체가 아니에요.")
    try:
        spec = app_spec.validate_spec(data.get("spec"))
    except app_spec.SpecError as exc:
        raise ValueError(f"설계도 검사: {exc}") from None
    features = [f.strip()[:80] for f in data.get("features") or [] if isinstance(f, str) and f.strip()][:12]
    shared = data.get("shared") is True and len(family_repo.list_members(me_conn)) > 1
    brief = re.sub(r"```json\s*\{.*?\}\s*```", "", text, flags=re.S).strip()[:4000]
    return {"spec": spec, "seed": [], "brief": brief, "code_brief": "", "shared": shared, "features": features}


def _card(request: str, draft: str, turn: dict, app_id: int | None, round_no: int) -> dict:
    return {"request": request, "questions": questions_of(turn["ask"]) if turn["ask"] else [], "round": round_no,
            "rounds": plan.MAX_ROUNDS, "engine": ENGINE, "session": turn["session"], "draft": draft, "app_id": app_id}


def _said(turn: dict, default: str) -> str:
    text = (turn.get("say") or "").strip()
    return text[:REPORT_CHARS] if text else default


def _planned(me_conn, request: str, draft: str, turn: dict, round_no: int, progress: stages.Progress) -> dict:
    out: dict = {"build": None, "plan": None, "questions": None, "error": None, "reply": ""}
    for attempt in range(PLAN_TRIES + 1):
        if turn["error"]:
            out["error"] = f"앱 계획을 세우지 못했어요: {turn['error'][:300]}"
            return out
        if turn["plan"] is None:  # questions, or it only talked: what it said is its question
            out["questions"] = _card(request, draft, turn, None, round_no)
            out["reply"] = _said(turn, ASKING) if turn["ask"] is None else ASKING
            return out
        try:
            settled = plan_of(me_conn, turn["plan"])
        except ValueError as exc:
            if attempt == PLAN_TRIES:
                out["error"] = f"기획서를 만들지 못했어요: {exc}"
                return out
            turn = _turn(draft, PLAN_AGAIN.format(error=exc), "plan", turn["session"], progress,
                         stages.PROGRESS_AGENT_PLAN)
            continue
        out["plan"] = {**plan.card(request, settled), "engine": ENGINE, "session": turn["session"], "draft": draft,
                       "app_id": None}
        out["reply"] = PLAN_READY
        return out
    return out


def check(me_conn, folder: Path, app: dict | None, shared: bool) -> dict:
    """life's own check of a draft: the spec, the starter records, the screen's rules, and every job and
    action run as a test. {build (the preview's dict, as make.build gives it, or None when the spec does
    not pass), problem (what to hand back, or None)}."""
    try:
        raw = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
        spec = app_spec.validate_spec(raw)
    except app_spec.SpecError as exc:
        return {"build": None, "problem": f"spec.json 설계도 검사: {exc}"}
    except (OSError, ValueError) as exc:
        return {"build": None, "problem": f"spec.json을 읽지 못했어요: {exc}"}
    problems: list[str] = []
    seed: list[dict] = []
    if app is None and (folder / "seed.json").is_file():
        try:
            seed = app_spec.clean_seed(spec, json.loads((folder / "seed.json").read_text(encoding="utf-8")))
        except ValueError as exc:
            problems.append(f"seed.json을 읽지 못했어요: {exc}")
    screen = screen_error = None
    try:
        screen = app_screen.check_screen((folder / "screen.html").read_text(encoding="utf-8"))
    except app_spec.SpecError as exc:
        screen_error = str(exc)
    except OSError:
        screen_error = "screen.html이 없어요."
    if screen_error:
        problems.append(f"screen.html 화면 규칙: {screen_error}")
    code = code_error = None
    tests: list[dict] = []
    if app_spec.has_code(spec):
        try:
            code = (folder / "app.py").read_text(encoding="utf-8")
            compile(code, "app.py", "exec")
        except OSError:
            code_error = "app.py가 없어요."
        except SyntaxError as exc:
            code_error = f"파이썬 문법 오류: {exc}"
        else:
            member = db_util.member_of(me_conn) or db_conn.OWNER_ID
            tests, results = build_code.test_runs(member, spec, code, seed)
            failed = [t for t in tests if not t["ok"]]
            if failed:
                code_error = "시험 실행에서 다 되지 않았어요: " + ", ".join(
                    f"{t['label']} ({t['error']})" for t in failed)[:400]
                problems.append(build_code.problem_text(tests, results))
        if code_error and not tests:
            problems.append(f"app.py: {code_error}")
    build = {"app_id": app["id"] if app else None, "spec": spec, "summary": app_spec.describe(spec), "seed": seed,
             "screen": screen, "screen_error": screen_error, "dropped": dropped(app["spec"], spec) if app else [],
             "code": code, "code_tests": tests, "code_error": code_error, "code_brief": "", "shared": shared}
    return {"build": build, "problem": "\n\n".join(problems) or None}


def _built(me_conn, request: str, app: dict | None, draft: str, turn: dict, *, shared: bool,
           progress: stages.Progress, round_no: int = 1) -> dict:
    out: dict = {"build": None, "plan": None, "questions": None, "error": None, "reply": ""}
    checked: dict = {"build": None, "problem": None}
    for attempt in range(MAX_FIXES + 1):
        if turn["error"]:
            out["error"] = f"앱을 만들지 못했어요: {turn['error'][:300]}"
            return out
        if turn["ask"] is not None:  # it needs to know something first
            out["questions"] = _card(request, draft, turn, app["id"] if app else None, round_no)
            out["reply"] = ASKING
            return out
        progress(stages.PROGRESS_AGENT_CHECK)
        checked = check(me_conn, engine.draft_path(draft), app, shared)
        if not checked["problem"] or attempt == MAX_FIXES:
            break
        log.info("builder: check found (try %d): %s", attempt + 1, checked["problem"][:300])
        turn = _turn(draft, GO_FIX.format(problem=checked["problem"][:6000]), "build", turn["session"], progress,
                     stages.PROGRESS_AGENT_FIX)
    build = checked["build"]
    if build is None:
        out["error"] = f"앱을 만들지 못했어요: {checked['problem']}"[:500]
        return out
    build.update(engine=ENGINE, session=turn["session"], draft=draft, report=_said(turn, ""))
    out["build"] = build
    out["reply"] = _said(turn, CHANGED if app else MADE)
    if build["code_error"]:
        out["reply"] += "\n\n" + MADE_WITH_FAILED_TESTS
    return out


# ---- the two ways in ---------------------------------------------------------------------------------

def for_request(me_conn, request: str, app: dict | None, history: str, message: str, replies: list[dict], *,
                progress: stages.Progress = stages.quiet) -> dict:
    """A request to make or change an app, as make.for_request answers it."""
    app_id = app["id"] if app else None
    card = open_card(replies, app_id)
    if card and not continues(card, message):
        card = None
    rounds = rounds_asked(replies)
    if app is None:
        if card:
            draft, session, request, prompt = card["draft"], card["session"], card["request"], message
        else:
            draft, session, prompt = engine.new_draft(), None, _first_prompt(me_conn, request, history)
        if plan.SKIP_QUESTIONS in message.replace("줘요", "줘") or rounds >= plan.MAX_ROUNDS:
            prompt += NO_MORE_QUESTIONS
        fresh = _first_prompt(me_conn, request, f"{history}\n{message}")
        turn = _turn(draft, prompt, "plan", session, progress, stages.PROGRESS_AGENT_PLAN, fresh=fresh)
        return _planned(me_conn, request, draft, turn, rounds + 1, progress)
    fresh = _change_prompt(me_conn, request, app, history)
    if card:  # it asked something about this change: go on
        draft, session, prompt = card["draft"], card["session"], message
    else:
        draft, session, prompt = engine.new_draft(), app_session(app["id"]), fresh
        _fill(engine.draft_path(draft), app)
    turn = _turn(draft, prompt, "build", session, progress, stages.PROGRESS_AGENT_BUILD, fresh=fresh)
    return _built(me_conn, request, app, draft, turn, shared=app["shared"], progress=progress, round_no=rounds + 1)


def change(me_conn, app: dict, prompt: str, *, request: str, progress: stages.Progress = stages.quiet) -> dict:
    """A change nobody waits for (heal.py): the app's own session (or a new one) on a draft of its files,
    then life's check and its fix loop. As for_request answers it."""
    draft = engine.new_draft()
    _fill(engine.draft_path(draft), app)
    session = app_session(app["id"])
    turn = _turn(draft, prompt, "build", session, progress, stages.PROGRESS_AGENT_BUILD,
                 fresh=prompt if session else None)
    return _built(me_conn, request, app, draft, turn, shared=app["shared"], progress=progress)


def from_plan(me_conn, card: dict, *, progress: stages.Progress = stages.quiet) -> dict:
    """만들기 on a 기획서 this engine made: the session goes on in build mode."""
    turn = _turn(card["draft"], GO_BUILD, "build", card["session"], progress, stages.PROGRESS_AGENT_BUILD)
    done = _built(me_conn, card["request"], None, card["draft"], turn, shared=bool(card.get("shared")),
                  progress=progress)
    if done["error"]:
        done["reply"] = done["error"]
    return done
