"""Where a build is, for the member who waits: the line on the waiting bubble, the bar under it, and
the words of the push when it is done. docs/impl/42-assistant-builder.md

A build takes minutes. While it runs, the caller's `progress(text)` gets one of the PROGRESS texts
(the chat puts it on the turn); build_stage turns that text and the time since into a step and a
percent.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Callable

from life.core.push import clip

Progress = Callable[[str], None]  # what a build tells its caller while it runs: one of PROGRESS_*

PROGRESS_PLAN = "앱을 설계하는 중이에요."
PROGRESS_SCREEN = "앱 화면을 짜는 중이에요. 2~5분 걸릴 수 있어요."
PROGRESS_FIX = "화면에서 고칠 곳이 있어 다시 짜는 중이에요."
PROGRESS_CODE = "앱 서버 코드를 짜고 시험으로 돌려 보는 중이에요. 몇 분 걸릴 수 있어요."
PROGRESS_CODE_FIX = "시험 실행에서 고칠 곳이 있어 코드를 다시 짜는 중이에요."
# The build progress bar: (progress text, step, start %, end %, seconds to go ~63% of the way). A
# stage creeps toward its end and never reaches it; the fix starts near where a screen usually is.
# Claude Code (engine.py, session.py): what it is doing now follows the stage after DETAIL
PROGRESS_AGENT_PLAN = "요청을 살펴보고 계획을 세우는 중이에요."
PROGRESS_AGENT_BUILD = "앱을 만드는 중이에요. 몇 분 걸릴 수 있어요."
PROGRESS_AGENT_FIX = "시험에서 고칠 곳이 있어 고치는 중이에요."
PROGRESS_AGENT_CHECK = "만든 앱을 시험으로 돌려 보는 중이에요."
DETAIL = " · "  # "<stage> · <what it is doing>": the stage alone moves the bar

BUILD_STEPS = ("설계", "만들기", "시험")
BUILD_STAGES = ((PROGRESS_PLAN, 0, 3, 20, 50), (PROGRESS_CODE, 1, 20, 45, 120), (PROGRESS_CODE_FIX, 1, 35, 50, 120),
                (PROGRESS_SCREEN, 1, 50, 90, 150), (PROGRESS_FIX, 1, 80, 97, 120),
                (PROGRESS_AGENT_PLAN, 0, 3, 25, 120), (PROGRESS_AGENT_BUILD, 1, 25, 80, 360),
                (PROGRESS_AGENT_FIX, 1, 50, 85, 240), (PROGRESS_AGENT_CHECK, 2, 85, 97, 60))


def stage_of(progress: str | None) -> str:
    """The stage part of a progress text (what moves the bar)."""
    return (progress or "").split(DETAIL, 1)[0]


def with_detail(progress: Progress, stage: str) -> Callable[[str, str], None]:
    """What the engine calls for each tool Claude Code uses: the stage with a few words after it."""
    return lambda _kind, text: progress(f"{stage}{DETAIL}{text}" if text else stage)


def quiet(text: str) -> None:
    """The progress of a build nobody waits for."""


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def elapsed_text(seconds: int) -> str:
    minutes, sec = divmod(max(0, int(seconds)), 60)
    return f"{minutes}분 {sec}초째" if minutes else f"{sec}초째"


def build_stage(turn: dict, now: datetime | None = None) -> dict | None:
    """Where an app build of a waiting turn is, for its progress bar: {step, steps, percent,
    elapsed}. None when the turn is not building an app (yet). `turn` needs status, progress,
    progress_at and created_at."""
    if turn.get("status") not in ("queued", "running"):
        return None
    stage = next((st for st in BUILD_STAGES if st[0] == stage_of(turn.get("progress"))), None)
    if stage is None:
        return None
    _text, step, low, high, pace = stage
    now = now or datetime.now(timezone.utc)
    since = _parse_time(turn.get("progress_at")) or now
    began = _parse_time(turn.get("created_at")) or since
    gone = max(0.0, (now - since).total_seconds())
    percent = low + (high - low) * (1 - math.exp(-gone / pace))
    elapsed = int(max(0.0, (now - began).total_seconds()))
    return {"step": step, "steps": list(BUILD_STEPS), "percent": round(percent, 1), "elapsed": elapsed,
            "elapsed_text": elapsed_text(elapsed)}


def done_words(build: dict | None, plan: dict | None, error: str | None) -> tuple[str, str] | None:
    """(title, body) of the push when a build has finished: the 기획서 is ready, the preview is ready,
    or it failed. None when the turn built nothing."""
    if not build and not plan and not error:
        return None
    if plan and not build:
        spec = plan["spec"]
        body = f"{spec.get('icon') or ''} {spec.get('name') or '앱'}: 보고 '만들기'를 누르거나 고칠 점을 말해 주세요.".strip()
        return "기획서가 준비됐어요", body
    if build:
        spec = build["spec"]
        name = f"{spec.get('icon') or ''} {spec.get('name') or '앱'}".strip()
        title = "고친 앱 미리보기가 준비됐어요" if build.get("app_id") else "새 앱 미리보기가 준비됐어요"
        if not build.get("screen"):
            body = f"{name}: 화면은 못 짰지만 설계는 준비됐어요."
        elif build.get("code_error"):
            body = f"{name}: 미리보기는 됐지만 시험 실행에서 안 된 게 있어요."
        elif build.get("app_id"):
            body = f"{name}: 눌러 보고 '이대로 고치기'를 누르면 바뀌어요."
        else:
            body = f"{name}: 눌러 보고 '이대로 만들기'를 누르면 앱이 생겨요."
        return title, body
    return "앱을 만들지 못했어요", clip(error, 80)
