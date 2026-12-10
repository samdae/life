"""가족: joining with an invitation link, the members and invitations of 설정, one's own name and password.
The data is in life.core.family; what the API addresses do is an action each (actions.py).

docs/impl/45-assistant-family.md"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from life.assistant.family import actions as family_actions  # noqa: F401 - registers the family's actions
from life.core import actions, auth, registry
from life.core import family as family_repo
from life.core.context import Ctx
from life.core.db import util as db_util
from life.core.db.conn import connect_member
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.web.server import as_dict, family_db, me_db, member_of, render

log = logging.getLogger("life.web")
router = APIRouter()


def _member_profile(me_conn, member_id: int) -> dict:
    """Another member's profile (their own values and the household's)."""
    if db_util.member_of(me_conn) == member_id:
        return profile_repo.get_profile(me_conn)
    other = connect_member(member_id)
    try:
        return profile_repo.get_profile(other)
    finally:
        other.close()


def _family_view(me_conn, member: dict) -> dict:
    """설정 > 가족: every member with how far their profile is (the 30% rule), the open invites
    for the admin."""
    members = []
    for m in family_repo.list_members(me_conn):
        share = fields.completeness(_member_profile(me_conn, m["id"]))
        members.append({"id": m["id"], "name": m["name"], "is_admin": m["is_admin"], "is_me": m["id"] == member["id"],
                        "percent": share["percent"], "enough": share["enough"],
                        "last_login_at": m["last_login_at"], "has_password": m["has_password"]})
    return {"members": members, "me": member, "invite_days": family_repo.INVITE_DAYS,
            "invites": family_repo.list_invites(me_conn) if member["is_admin"] else []}


# ---- joining the family with an invitation link ----


def _join_page(request: Request, *, token: str | None, invite: dict | None, status: int = 200,
               error: str | None = None, name: str | None = None) -> Response:
    return render(request, "join.html", status=status if invite else 404, bare=True, token=token,
                  invite=invite, error=error,
                  join_name=name if name is not None else (invite or {}).get("name", ""),
                  min_length=auth.min_password_length(),
                  least_percent=round(fields.BENEFIT_MIN_SHARE * 100))


@router.get("/join/{token}")
def join_page(request: Request, token: str, family=Depends(family_db)):
    invite = family_repo.find_invite(family, token)
    return _join_page(request, token=token, invite=invite)


@router.post("/join/{token}")
async def join_submit(request: Request, token: str, family=Depends(family_db)):
    """A new member: their row, password and own file, then they are logged in. Not an action: whoever
    sends this form is not a member yet."""
    invite = family_repo.find_invite(family, token)
    if invite is None:
        return _join_page(request, token=None, invite=None)
    form = await request.form()
    raw_name = str(form.get("name") or "")
    password = str(form.get("password") or "")
    try:
        name = family_repo.clean_name(raw_name)
    except ValueError as exc:
        return _join_page(request, token=token, invite=invite, status=400, error=str(exc), name=raw_name)
    problem = auth.validate_new_password(password)
    if problem is None and password != str(form.get("password2") or ""):
        problem = "두 번 적은 비밀번호가 달라요."
    if problem:
        return _join_page(request, token=token, invite=invite, status=400, error=problem, name=name)
    if not family_repo.claim_invite(family, invite["id"]):  # the same link was used a moment ago
        return _join_page(request, token=None, invite=None)
    member_id = family_repo.add_member(family, name)
    family_repo.set_invite_member(family, invite["id"], member_id)
    auth.set_password(family, password, member_id)
    connect_member(member_id).close()  # their own file
    family_repo.touch_login(family, member_id)
    log.info("member %s joined", member_id)
    response = RedirectResponse("/profile?welcome=1", status_code=303)
    auth.set_session_cookie(response, request, family_repo.get_member(family, member_id))
    return response


# ---- members, invitations, one's own name and password: each is an action (actions.py) ----


@router.post("/api/family/invites")
def family_invite(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """A one-time link for a new member (only its hash is kept: the link is shown once)."""
    name = str((as_dict(payload) or {}).get("name") or "")
    with Ctx.of(request, me) as ctx:
        made = actions.run(ctx, "family.invite", {"name": name})
    # the whole address: under life's public address, else under the one this request came to
    url = made["url"] or f"{str(request.base_url).rstrip('/')}{made['path']}"
    return {"ok": True, "url": url, "days": made["days"]}


@router.post("/api/family/invites/{invite_id}/cancel")
def family_invite_cancel(invite_id: int, request: Request, me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "family.invite_cancel", {"invite_id": invite_id})


@router.post("/api/family/members/{member_id}/remove")
def family_remove(member_id: int, request: Request, me=Depends(me_db)):
    """The action goes on only with the member's name typed (the chat has the admin type it). This
    screen asked in a dialog instead (family.js, Life.confirm), so the route gives the name itself."""
    target = family_repo.get_member(me, member_id)
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "family.member_remove", {"member_id": member_id},
                           typed=(target or {}).get("name"))


@router.post("/api/family/me/name")
def family_rename(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    name = str((as_dict(payload) or {}).get("name") or "")
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "family.rename_me", {"name": name})


@router.post("/api/family/me/password")
def family_password(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """A new password for the member who is logged in. Their other devices log out; this one
    gets a new cookie."""
    data = as_dict(payload) or {}
    with Ctx.of(request, me) as ctx:
        ctx.address = auth.client_address(request)  # wrong guesses count against this address too, as at the login
        actions.run(ctx, "family.password",
                    {"passwords": {"current": data.get("current"), "password": data.get("password")}})
        member = family_repo.get_member(me, ctx.member_id)
    response = JSONResponse({"ok": True})
    auth.set_session_cookie(response, request, member)
    return response


registry.add_settings_section("family", 20, "_settings_family.html",
                              lambda ctx, request: {"family": _family_view(ctx.me, member_of(request)),
                                                    "least_percent": round(fields.BENEFIT_MIN_SHARE * 100)},
                              script="family.js")
registry.add_settings_section("account", 120, "_settings_account.html", script="family.js")
