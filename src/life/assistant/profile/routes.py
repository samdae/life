"""프로필: the form of the member's situation and saving it. The fields are in life.core.profile.

docs/impl/44-assistant-profile.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from life.core import family as family_repo
from life.core import registry
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web import server
from life.core.web.server import as_dict, bad_request, me_db, member_of

router = APIRouter()


@router.get("/profile")
def profile_page(request: Request, welcome: int = 0, me=Depends(me_db)):
    profile = profile_repo.get_profile(me)
    share = fields.completeness(profile)
    data = {"groups": profile_view.profile_groups(profile), "profile_empty": not profile, "welcome": bool(welcome),
            "member_name": member_of(request)["name"], "share": share, "share_text": profile_view.share_text(share),
            "least_percent": round(fields.BENEFIT_MIN_SHARE * 100), "family_size": len(family_repo.list_members(me))}
    return server.page(request, "profile", data, title="프로필 · life", tab="settings")


@router.put("/api/profile")
def profile_save(payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    values = as_dict(data.get("values")) if data else None
    if values is None:
        return bad_request()
    clean: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for key, raw in values.items():
        if key not in fields.FIELD_BY_KEY:
            errors[key] = "알 수 없는 항목이에요."
            continue
        try:
            clean[key] = fields.validate_value(key, raw)
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        return JSONResponse({"ok": False, "error": "입력한 값을 확인해 주세요.",
                             "errors": errors, "profile_hash": profile_repo.profile_hash(me)},
                            status_code=400)
    new_hash = profile_repo.set_profile_values(me, clean) if clean else profile_repo.profile_hash(me)
    share = fields.completeness(profile_repo.get_profile(me))
    return {"ok": True, "profile_hash": new_hash, "errors": {}, "saved": clean,
            "share": {"percent": share["percent"], "enough": share["enough"], "text": profile_view.share_text(share)}}


def _settings(ctx, request) -> dict:
    profile = profile_repo.get_profile(ctx.me)
    groups = profile_view.profile_groups(profile)
    return {"profile_filled": sum(g["filled"] for g in groups), "profile_total": sum(g["total"] for g in groups),
            "share": fields.completeness(profile), "least_percent": round(fields.BENEFIT_MIN_SHARE * 100)}


registry.add_settings_section("me", 10, "_settings_me.html", _settings)
