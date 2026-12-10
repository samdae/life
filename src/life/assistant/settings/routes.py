"""설정: one page of sections. Each domain brings its own (registry.add_settings_section: a partial template and
the names it needs); this module draws them in order and owns 화면 테마, 알림, 모델 사용량 and life 정보.

docs/impl/46-assistant-settings.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.assistant.settings import actions as settings_actions
from life.assistant.settings import views
from life.core import actions, push, registry
from life.core.context import Ctx
from life.core.web.server import THEME_CHOICES, as_dict, bad_request, me_db, render

router = APIRouter()


@router.get("/settings")
def settings_page(request: Request, me=Depends(me_db)):
    """Every section a domain registered, in its order. A section whose context answers None is not
    for this member and is left out, with its script."""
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


# ---- the sections this domain owns ----


def _push(ctx, request) -> dict:
    return {"subscriptions": len(push.list_subscriptions(ctx.me))}


def _usage(ctx, request) -> dict:
    """모델 사용량 is the admin's: for anyone else its partial draws nothing."""
    return {"model_usage": views.model_usage_view() if ctx.is_admin else None}


registry.add_settings_section("theme", 40, "_settings_theme.html", script="settings.js")
registry.add_settings_section("push", 60, "_settings_push.html", _push, script="settings.js")
registry.add_settings_section("usage", 80, "_settings_usage.html", _usage)
registry.add_settings_section("about", 130, "_settings_about.html")
