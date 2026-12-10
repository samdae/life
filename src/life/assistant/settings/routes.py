"""설정: one page of sections. Each domain brings its own (registry.add_settings_section: a partial template and
the names it needs); this module draws them in order and owns 화면 테마, 알림, 모델 사용량 and life 정보.

docs/impl/46-assistant-settings.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.assistant.settings import actions as settings_actions
from life.core import actions, config, push, registry
from life.core.context import Ctx
from life.core.web.server import THEME_CHOICES, as_dict, bad_request, me_db, member_of, render

router = APIRouter()


@router.get("/settings")
def settings_page(request: Request, me=Depends(me_db)):
    sections, context = [], {}
    with Ctx.of(request, me) as ctx:
        for section in registry.settings_sections():
            names = section.context(ctx, request) if section.context else {}
            if names is None:  # not for this member
                continue
            context.update(names)
            sections.append(section)
    scripts = list(dict.fromkeys(s.script for s in sections if s.script))
    return render(request, "settings.html", tab="settings", sections=sections, scripts=scripts, **context)


@router.post("/api/prefs/theme")
def theme_choice(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """화면 테마: follow the phone (system), light or dark. App screens follow it too."""
    value = (as_dict(payload) or {}).get("value")
    if value not in THEME_CHOICES:  # in this screen's words (the action's own check answers in the general ones)
        return bad_request(settings_actions.CHOOSE_THEME)
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "prefs.theme", {"value": value})


TASK_LABELS = {"build": "앱 만들기", "build_screen": "앱 만들기", "chat": "채팅", "judge": "판정"}


def _model_usage_view() -> list[dict]:
    """설정 > 모델 사용량 (admin): Codex and Claude, what each runs and how much it used."""
    from life.core.llm import usage
    from life.core.llm.provider import claude_tasks

    cfg = config.settings()
    tasks = claude_tasks() if cfg.llm_provider == "codex" else frozenset()
    claude_role = ("전부" if cfg.llm_provider == "claude" else
                   ", ".join(dict.fromkeys(TASK_LABELS.get(t, t) for t in sorted(tasks))) or "쓰지 않음")
    codex_role = "쓰지 않음" if cfg.llm_provider != "codex" else ("그 밖의 전부" if tasks else "전부")
    roles = {"codex": ("Codex", codex_role, "ChatGPT 구독 한도(주간, TradingAgents와 같이 씀)"),
             "claude": ("Claude", claude_role, "Claude API 크레딧(월 $200)")}
    return [{**row, "label": roles[row["key"]][0], "role": roles[row["key"]][1], "paid_by": roles[row["key"]][2]}
            for row in usage.summary()]


registry.add_settings_section("theme", 40, "_settings_theme.html", script="settings.js")
registry.add_settings_section("push", 60, "_settings_push.html",
                              lambda ctx, request: {"subscriptions": len(push.list_subscriptions(ctx.me))},
                              script="settings.js")
registry.add_settings_section("usage", 80, "_settings_usage.html", lambda ctx, request: {
    "model_usage": _model_usage_view() if member_of(request)["is_admin"] else None})
registry.add_settings_section("about", 130, "_settings_about.html")
