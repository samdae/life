"""From a request to an app: what one request to make or change an app comes to, and the app itself
from a settled design. docs/impl/42-assistant-builder.md

for_request: a new app gets questions or its 기획서 and stops there (the member's 만들기 goes on with
from_plan); a change to an app is designed and made in one go. build: the app's code (written and
test-run, when the design has jobs, actions or accounts) and then its screen. Nothing is stored
here: the caller keeps what comes back and makes the app only when the member says so.

The caller says who waits with `progress` (one of stages.PROGRESS_*); nothing here knows the chat.
"""

from __future__ import annotations

import logging

from life.assistant.builder import code as build_code
from life.assistant.builder import material, plan, stages
from life.assistant.builder import screen as build_screen
from life.core.llm.provider import LLMCancelled, LLMProvider
from life.tools.appkit import repo as app_repo
from life.tools.appkit import spec as app_spec

log = logging.getLogger("life.pipeline")

NO_CODE = "앱 코드를 받지 못했어요."
MADE_FROM_PLAN = "기획서대로 만들었어요. 미리보기를 눌러 보고 '이대로 만들기'를 누르면 앱이 생겨요."
MADE_WITH_FAILED_TESTS = " 다만 시험 실행에서 다 되지 않은 게 있어요. 아래를 보고 그대로 만들거나 고칠 점을 말해 주세요."


def dropped(old: dict, new: dict) -> list[str]:
    """Labels of collections and fields of the old spec that the new one no longer has."""
    out = []
    new_colls = {c["key"]: c for c in new["collections"]}
    for c in old["collections"]:
        nc = new_colls.get(c["key"])
        if nc is None:
            out.append(c["label"])
            continue
        keys = {f["key"] for f in nc["fields"]}
        out.extend(f"{c['label']}의 {f['label']}" for f in c["fields"] if f["key"] not in keys)
    return out


def build(me_conn, request: str, spec: dict, seed: list[dict], brief: str, code_brief: str, app: dict | None,
          history: str, shared: bool, provider: LLMProvider, *, progress: stages.Progress = stages.quiet) -> dict:
    """The app itself from a settled design: its code (written and test-run) and its screen.
    `app`: the app being changed, None for a new one."""
    code = None
    if app_spec.has_code(spec):
        progress(stages.PROGRESS_CODE)
        try:
            code = build_code.write(me_conn, request, spec, code_brief, seed, app, history, provider,
                                    progress=progress)
        except LLMCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the screen and the records still stand
            log.warning("build: code call failed: %s", exc)
            code = {"code": None, "tests": [], "error": NO_CODE, "tries": 0}
    records = app_repo.list_records(me_conn, app["id"]) if app else []
    sample = material.data_sample(seed, records)
    if code and code.get("tests"):
        brief = (brief + "\n\n시험 실행에서 앱 코드가 돌려준 값(화면이 life.call로 받는 모양):\n"
                 + "\n".join(f"- {t['key']}: {t['result']}" for t in code["tests"] if t.get("result"))).strip()

    progress(stages.PROGRESS_SCREEN)
    screen, screen_error = build_screen.write(request, spec, brief, sample, app, history, provider,
                                              progress=progress)
    return {"app_id": app["id"] if app else None, "spec": spec, "summary": app_spec.describe(spec),
            "seed": seed, "screen": screen, "screen_error": screen_error,
            "dropped": dropped(app["spec"], spec) if app else [],
            "code": (code or {}).get("code"), "code_tests": (code or {}).get("tests") or [],
            "code_error": (code or {}).get("error"), "code_brief": code_brief,
            "shared": shared if app is None else app["shared"]}


def for_request(me_conn, request: str, app: dict | None, history: str, ask: bool, provider: LLMProvider, *,
                round_no: int = 1, progress: stages.Progress = stages.quiet) -> dict:
    """The build calls for one app request: {build, plan, questions, error, reply}. A new app stops
    at its 기획서 (plan); the member's 만들기 makes it (from_plan)."""
    progress(stages.PROGRESS_PLAN)
    done = plan.design(me_conn, request, app, history, ask, provider, round_no=round_no)
    out = {"build": None, "plan": None, "questions": done["questions"], "error": done["error"],
           "reply": done["reply"]}
    design = done["design"]
    if design is None:
        return out
    if app is None:
        out["plan"] = plan.card(request, design)
        return out
    out["build"] = build(me_conn, request, design["spec"], design["seed"], design["brief"], design["code_brief"],
                         app, history, design["shared"], provider, progress=progress)
    return out


def from_plan(me_conn, card: dict, history: str, provider: LLMProvider, *,
              progress: stages.Progress = stages.quiet) -> dict:
    """만들기 on a 기획서 (plan.card): make the app it describes, with no design call. {build, reply}."""
    made = build(me_conn, card["request"], app_spec.validate_spec(card["spec"]), card.get("seed") or [],
                 card.get("brief") or "", card.get("code_brief") or "", None, history, bool(card.get("shared")),
                 provider, progress=progress)
    reply = MADE_FROM_PLAN + (MADE_WITH_FAILED_TESTS if made.get("code_error") else "")
    return {"build": made, "reply": reply}
