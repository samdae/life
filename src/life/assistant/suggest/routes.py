"""먼저 말 거는 비서: how often and about what (설정), and the member's reaction to what it said.

docs/impl/43-assistant-suggest.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from life.assistant.suggest import nudge
from life.core import config, registry
from life.core.web.server import as_dict, bad_request, json_error, me_db

router = APIRouter()


@router.post("/api/prefs/nudge")
def nudge_prefs(payload: Any = Body(default=None), me=Depends(me_db)):
    """{level?: off|sometimes|normal|often, kinds?: [kind], nudge_id?: the intro answered}"""
    data = as_dict(payload) or {}
    level, kinds, nudge_id = data.get("level"), data.get("kinds"), data.get("nudge_id")
    if level is None and kinds is None:
        return bad_request("바꿀 것이 없어요.")
    try:
        if isinstance(nudge_id, int) and not isinstance(nudge_id, bool) and level is not None:
            nudge.answer_intro(me, nudge_id, level)
            level = None
        nudge.set_prefs(me, level=level, kinds=kinds)
    except ValueError:
        return bad_request("비서 설정을 알 수 없어요.")
    return {"ok": True, "level": nudge.level_of(me), "kinds": nudge.kinds_of(me)}


@router.post("/api/nudges/items/{item_id}/react")
def nudge_react(item_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    """해 줘 (acted), 좋아요 (liked) or 관심 없어요 (dismissed) on one item."""
    reaction = (as_dict(payload) or {}).get("reaction")
    if reaction not in nudge.REACTIONS:
        return bad_request("반응을 알 수 없어요.")
    done = nudge.react(me, item_id, reaction)
    if done is None:
        return json_error(404, "찾지 못했어요.")
    return {"ok": True, "reaction": reaction}


@router.post("/api/nudges/{nudge_id}/less")
def nudge_less(nudge_id: int, me=Depends(me_db)):
    """덜 자주: one step fewer messages."""
    if nudge.get_nudge(me, nudge_id) is None:
        return json_error(404, "찾지 못했어요.")
    return {"ok": True, **nudge.less_often(me, nudge_id)}


def _settings(ctx, request) -> dict:
    return {"assistant": {"level": nudge.level_of(ctx.me), "levels": list(nudge.LEVEL_LABELS.items()),
                          "kinds": nudge.kinds_of(ctx.me), "kind_choices": list(nudge.KIND_LABELS.items()),
                          "cap": nudge.weekly_cap(ctx.me, config.today_local())}}


registry.add_settings_section("assistant", 50, "_settings_assistant.html", _settings, script="suggest.js")
registry.add_worker(nudge.start_worker)
