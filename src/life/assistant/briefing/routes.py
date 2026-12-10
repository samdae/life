"""The first screen, the home (/apps) and the briefing tab, and what the member sets on them (확인 on a coming row,
the order of the app icons, which of the two / opens).

docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import RedirectResponse

from life.assistant.briefing import hub, remind
from life.core import config, registry
from life.core.db import kv
from life.core.web.server import as_dict, bad_request, me_db, policy_db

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


@router.post("/api/prefs/home")
def home_choice(payload: Any = Body(default=None), me=Depends(me_db)):
    """What / opens: the home (apps) or the briefing."""
    data = as_dict(payload)
    if data is None or data.get("value") not in hub.HOME_CHOICES:
        return bad_request("첫 화면은 홈이나 브리핑 중에서 골라 주세요.")
    kv.set(me, hub.KV_HOME, data["value"])
    return {"ok": True, "value": data["value"]}


@router.post("/api/coming/seen")
def coming_seen(payload: Any = Body(default=None), me=Depends(me_db)):
    """다가오는 일 → 확인: hide that row (until its date changes). {key, date, undo?}"""
    data = as_dict(payload)
    key = (data or {}).get("key")
    day = (data or {}).get("date")
    if not isinstance(key, str) or not key or len(key) > 80 or not isinstance(day, str):
        return bad_request("어떤 일인지 알 수 없어요.")
    try:
        date.fromisoformat(day)
    except ValueError:
        return bad_request("날짜가 맞지 않아요.")
    seen = hub.seen_rows(me, config.today_local())
    if data.get("undo"):
        seen.pop(key, None)
    else:
        seen[key] = day
    kv.set(me, hub.KV_COMING_SEEN, json.dumps(seen, ensure_ascii=False))
    return {"ok": True}


@router.post("/api/prefs/app-order")
def app_order(payload: Any = Body(default=None), me=Depends(me_db)):
    """The home's app icons in the order the member dragged them to. {order: [keys]}"""
    order = (as_dict(payload) or {}).get("order")
    if (not isinstance(order, list) or len(order) > 200
            or not all(isinstance(k, str) and re.fullmatch(r"[a-z]+\d*", k) for k in order)):
        return bad_request("앱 순서를 알 수 없어요.")
    kv.set(me, hub.KV_APP_ORDER, json.dumps(list(dict.fromkeys(order))))
    return {"ok": True}


registry.add_settings_section("home", 30, "_settings_home.html", lambda ctx, request: {
    "home_screen": kv.get(ctx.me, hub.KV_HOME) or hub.HOME_CHOICES[0]}, script="home-prefs.js")
registry.add_worker(remind.start_worker)
