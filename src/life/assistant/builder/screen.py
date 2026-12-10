"""The app's screen: one document written by the model, checked, and written again once when it
breaks a rule. docs/impl/42-assistant-builder.md

One call (`build_screen`, smart) writes the whole HTML from the spec, the brief of the design, a
sample of the data and, for a change, the screen the app has now. The rules are the frame's
(life.tools.appkit.screen.check_screen); the rule it broke goes into the second call.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from life.assistant.builder import stages
from life.core import config
from life.core.llm.provider import LLMCancelled, LLMProvider, load_schema, render_prompt
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec

log = logging.getLogger("life.pipeline")

SCREEN_IN_PROMPT_CHARS = 150_000
SCREEN_TRIES = 2
NO_SCREEN = "화면 코드를 받지 못했어요."


def ask_model(request: str, spec: dict, brief: str, sample: str, app: dict | None, history: str, problem: str,
              provider: LLMProvider) -> Any:
    """One build_screen call: the HTML as the model gave it (not checked)."""
    current = (app or {}).get("screen_html") or "없음"
    prompt = render_prompt(
        "build_screen", today=config.today_local().isoformat(), request=request, history=history,
        spec=json.dumps(spec, ensure_ascii=False, indent=1), brief=brief or "없음", seed_sample=sample,
        current_screen=current[:SCREEN_IN_PROMPT_CHARS], problem=problem)
    return provider.run("build_screen", prompt, schema=load_schema("build_screen"), tier="smart").data.get("html")


def write(request: str, spec: dict, brief: str, sample: str, app: dict | None, history: str,
          provider: LLMProvider, *, progress: stages.Progress = stages.quiet) -> tuple[str | None, str | None]:
    """(screen, error): the checked screen, or None with why (the rule it broke twice, or that the
    call failed). The spec stands either way: the basic screen shows an app without one."""
    screen = error = None
    problem = "없음"
    try:
        for attempt in range(1, SCREEN_TRIES + 1):
            html = ask_model(request, spec, brief, sample, app, history, problem, provider)
            try:
                screen = app_screen.check_screen(html)
                break
            except app_spec.SpecError as exc:
                log.info("build: screen attempt %d broke a rule: %s", attempt, exc)
                problem = error = str(exc)
                progress(stages.PROGRESS_FIX)
        if screen is not None:
            error = None
    except LLMCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - the spec still stands; the basic screen shows it
        log.warning("build: screen call failed: %s", exc)
        screen, error = None, NO_SCREEN
    return screen, error
