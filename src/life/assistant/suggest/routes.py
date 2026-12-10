"""먼저 말 거는 비서: how often and about what (설정), and the member's reaction to what it said.
What each address does is an action (actions.py); the chat does the same with a sentence.

docs/impl/43-assistant-suggest.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.assistant.suggest import actions as suggest_actions
from life.assistant.suggest import nudge, prefs, repo
from life.core import actions, registry
from life.core.context import Ctx
from life.core.web.server import as_dict, bad_request, me_db

router = APIRouter()


@router.post("/api/prefs/nudge")
def nudge_prefs(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """{level?: off|sometimes|normal|often, kinds?: [kind], nudge_id?: the intro answered}"""
    data = as_dict(payload) or {}
    level, kinds, nudge_id = data.get("level"), data.get("kinds"), data.get("nudge_id")
    if (level is not None and level not in tuple(prefs.LEVELS)) or (kinds is not None and not isinstance(kinds, list)):
        return bad_request(suggest_actions.UNKNOWN_PREFS)  # in this screen's words, not the action's general ones
    if not isinstance(nudge_id, int) or isinstance(nudge_id, bool):
        nudge_id = None  # no intro's number: the level is set like any other
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "prefs.nudge", {"level": level, "kinds": kinds, "nudge_id": nudge_id})


@router.post("/api/nudges/items/{item_id}/react")
def nudge_react(item_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """해 줘 (acted), 좋아요 (liked) or 관심 없어요 (dismissed) on one item."""
    reaction = (as_dict(payload) or {}).get("reaction")
    if reaction not in repo.REACTIONS:
        return bad_request(suggest_actions.UNKNOWN_REACTION)  # in this screen's words
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "nudge.react", {"item_id": item_id, "reaction": reaction})


@router.post("/api/nudges/{nudge_id}/less")
def nudge_less(nudge_id: int, request: Request, me=Depends(me_db)):
    """덜 자주: one step fewer messages."""
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "nudge.less", {"nudge_id": nudge_id})


def _settings(ctx, request) -> dict:
    """설정 > 비서: the member's choice and the week's cap as it stands."""
    return {"assistant": {"level": prefs.level_of(ctx.me), "levels": list(prefs.LEVEL_LABELS.items()),
                          "kinds": prefs.kinds_of(ctx.me), "kind_choices": list(prefs.KIND_LABELS.items()),
                          "cap": prefs.weekly_cap(ctx.me, ctx.today)}}


registry.add_settings_section("assistant", 50, "_settings_assistant.html", _settings, script="suggest.js")
registry.add_worker(nudge.start_worker)
