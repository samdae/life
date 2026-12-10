"""The shell's own addresses: health, the service worker and icons, logging in and out, the devices that get push notices.

docs/impl/12-core-web.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from life.core import actions, auth, push
from life.core import family as family_repo
from life.core.context import Ctx
from life.core.web.server import as_dict, bad_request, family_db, me_db, render, setup_page, static_path

router = APIRouter()

SHORT_PASSWORD_OUTSIDE = ("비밀번호가 짧아서 Cloudflare Access를 거치지 않은 외부 접속에서는 로그인을 막아 두었어요. "
                          "Access를 거쳐 들어오거나, PC에서 scripts\\life.ps1 set-password 로 "
                          "10자 이상으로 바꾸세요.")


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.post("/api/actions/{key}")
def run_action(key: str, request: Request, payload: Any = Body(None), me=Depends(me_db)):
    """Do a registered action for the member (life.core.actions): what a button calls with
    Life.act(key, args, typed). The action checks who may; a refusal is the usual {"error": ...}."""
    data = as_dict(payload) or {}
    with Ctx.of(request, me) as ctx:
        result = actions.run(ctx, key, data.get("args"), typed=data.get("typed"))
    return {"ok": True, "result": result}


@router.get("/sw.js")
def service_worker():
    return FileResponse(static_path("sw.js"), media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@router.get("/favicon.ico")
def favicon():
    return FileResponse(static_path("icons/favicon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})


@router.get("/manifest.webmanifest")
def manifest():
    return FileResponse(static_path("manifest.webmanifest"),
                        media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


# ---- login ----


def _login_members(family) -> list[dict]:
    return [m for m in family_repo.list_members(family) if m["has_password"]]


def _login_page(request: Request, family, *, target: str, status: int = 200,
                error: str | None = None, chosen: int | None = None) -> Response:
    members = [{"id": m["id"], "name": m["name"]} for m in _login_members(family)]
    return render(request, "login.html", status=status, bare=True, next=target, error=error,
                  members=members, chosen=chosen)


@router.get("/login")
def login_page(request: Request, next: str = "/", family=Depends(family_db)):
    if not auth.has_password(family):
        return setup_page(request)
    if auth.is_logged_in(request, family):
        return RedirectResponse(auth.safe_next(next), status_code=303)
    return _login_page(request, family, target=auth.safe_next(next))


@router.post("/login")
async def login_submit(request: Request, family=Depends(family_db)):
    if not auth.has_password(family):
        return setup_page(request)
    form = await request.form()
    password = str(form.get("password") or "")
    target = auth.safe_next(str(form.get("next") or "/"))
    members = _login_members(family)
    chosen = str(form.get("member") or "")
    member = members[0] if len(members) == 1 else None
    for m in members:
        if str(m["id"]) == chosen:
            member = m
    if member is None:
        return _login_page(request, family, target=target, status=400, error="누구인지 골라 주세요.")
    if auth.too_short_for_public(family, request, member["id"]):
        return _login_page(request, family, target=target, status=403, error=SHORT_PASSWORD_OUTSIDE,
                           chosen=member["id"])
    address = auth.client_address(request)
    if auth.is_locked_out(address):
        return _login_page(request, family, target=target, status=429, chosen=member["id"],
                           error="로그인에 여러 번 실패했어요. 15분 뒤에 다시 시도하세요.")
    if not auth.check_password(family, password, member["id"]):
        auth.record_failure(address)
        return _login_page(request, family, target=target, status=401, chosen=member["id"],
                           error="비밀번호가 맞지 않아요.")
    auth.clear_failures(address)
    family_repo.touch_login(family, member["id"])
    response = RedirectResponse(target, status_code=303)
    auth.set_session_cookie(response, request, member)
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    auth.clear_session_cookie(response)
    return response


# ---- push ----


@router.get("/api/push/key")
def push_key():
    return {"key": push.ensure_vapid_keys()[1]}


@router.post("/api/push/subscribe")
def push_subscribe(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    keys = as_dict(data.get("keys")) if data else None
    endpoint = data.get("endpoint") if data else None
    if not (isinstance(endpoint, str) and endpoint.startswith("https://") and keys
            and isinstance(keys.get("p256dh"), str) and keys["p256dh"]
            and isinstance(keys.get("auth"), str) and keys["auth"]):
        return bad_request("알림 구독 정보가 올바르지 않아요.")
    push.upsert_subscription(me, endpoint=endpoint, p256dh=keys["p256dh"],
                                auth=keys["auth"],
                                user_agent=(request.headers.get("user-agent") or "")[:300] or None)
    return {"ok": True}


@router.post("/api/push/unsubscribe")
def push_unsubscribe(payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    endpoint = data.get("endpoint") if data else None
    if not isinstance(endpoint, str) or not endpoint:
        return bad_request()
    push.delete_subscription(me, endpoint)
    return {"ok": True}


@router.post("/api/push/test")
def push_test(me=Depends(me_db)):
    return push.send_push(me, {"title": "life 알림 확인",
                               "body": "알림이 잘 도착했어요.\n아침 브리핑은 이렇게 할 일과 혜택을 몇 줄 보여 드려요.",
                               "url": "/settings", "tag": "test"})
