"""The first screen, the home (/apps) and the briefing tab, and what the member sets on them (확인 on a coming row,
the order of the app icons, which of the two / opens).

docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import RedirectResponse

from life.assistant.briefing import actions as _actions  # noqa: F401 - registers the briefing's actions
from life.assistant.briefing import hub, remind
from life.core import actions, registry
from life.core.context import Ctx
from life.core.db import kv
from life.core.web.server import as_dict, me_db, policy_db

router = APIRouter()


@router.get("/")
def first_screen(request: Request, say: str | None = None, policy=Depends(policy_db), me=Depends(me_db)):
    """The home (widgets and every app) or the briefing, as chosen in 설정. Links made when
    the chat was here (/?say=...) go on to the chat."""
    if say is not None:
        return RedirectResponse("/chat?" + urlencode({"say": say}), status_code=303)
    if kv.get(me, hub.KV_HOME) == "briefing":
        return hub.briefing_page(request, policy, me)
    return hub.home_page(request, policy, me)


@router.get("/briefing")
def briefing_hub(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """The master briefing: what is coming in every app, then a part per app (정부 혜택
    first, then the apps the owner made)."""
    return hub.briefing_page(request, policy, me)


@router.get("/apps")
def apps_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """The home: widgets over what is coming and the benefits, then every app at the same
    level — 정부 혜택 (built in) first, then the apps the owner made — and the projects that
    ended."""
    return hub.home_page(request, policy, me)


def _act(request: Request, me, key: str, payload: Any, names: tuple[str, ...]) -> dict:
    """Run one of the briefing's actions (actions.py) with the named values of the request's body."""
    data = as_dict(payload) or {}
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, key, {name: data[name] for name in names if data.get(name) is not None})


@router.post("/api/prefs/home")
def home_choice(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """What / opens: the home (apps) or the briefing. {value}"""
    return _act(request, me, "prefs.home", payload, ("value",))


@router.post("/api/coming/seen")
def coming_seen(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """다가오는 일 → 확인: hide that row (until its date changes). {key, date, undo?}"""
    return _act(request, me, "coming.seen", payload, ("key", "date", "undo"))


@router.post("/api/prefs/app-order")
def app_order(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """The home's app icons in the order the member dragged them to. {order: [keys]}"""
    return _act(request, me, "prefs.app_order", payload, ("order",))


registry.add_settings_section("home", 30, "_settings_home.html", lambda ctx, request: {
    "home_screen": kv.get(ctx.me, hub.KV_HOME) or hub.HOME_CHOICES[0]}, script="home-prefs.js")
registry.add_worker(remind.start_worker)
