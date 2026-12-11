"""The shell's own addresses: health, the service worker and icons, logging in and out, running an action,
the live stream of an open page, the devices that get push notices.

docs/impl/12-core-web.md"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse

from life.core import actions, auth, push
from life.core import family as family_repo
from life.core.actions import ActionError, Param, action
from life.core.context import Ctx
from life.core.web import live
from life.core.db.conn import connect_family
from life.core.web.server import as_dict, family_db, me_db, render, setup_page, static_path, theme_of

router = APIRouter()

SHORT_PASSWORD_OUTSIDE = ("비밀번호가 짧아서 Cloudflare Access를 거치지 않은 외부 접속에서는 로그인을 막아 두었어요. "
                          "Access를 거쳐 들어오거나, 서버에서 scripts\\life.ps1 set-password "
                          "(리눅스: life set-password)로 10자 이상으로 바꾸세요.")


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


@router.get("/api/events")
async def live_events(request: Request):
    """The stream an open page listens to (app.js): it says when the member's data changed, and the
    page then asks for itself again (life.core.web.live)."""
    return StreamingResponse(live.stream(request.state.member["id"], request.is_disconnected),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/sw.js")
def service_worker():
    return FileResponse(static_path("sw.js"), media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@router.get("/favicon.ico")
def favicon():
    return FileResponse(static_path("icons/favicon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})


# The colours of the phone's own bars around the installed app. Chrome paints Android's gesture bar (and
# the splash) with the manifest's theme_color, never with the page, so they are the page's bottom edge
# in the member's scheme (life-ui.css --edge-bottom: #0e1719 dark, #e9f1ee light).
EDGE_BOTTOM = {"dark": "#0e1719", "light": "#e9f1ee"}


def manifest_scheme(request: Request) -> str:
    """light or dark for the manifest: the member's 화면 테마, else what the phone says
    (Sec-CH-Prefers-Color-Scheme, asked for with Accept-CH), else dark."""
    family = connect_family()
    try:
        member = auth.session_member(request, family) if auth.has_password(family) else None
    except Exception:  # noqa: BLE001 - before setup: no member
        member = None
    finally:
        family.close()
    request.state.member = member
    theme = theme_of(request)
    if theme in EDGE_BOTTOM:
        return theme
    hint = request.headers.get("sec-ch-prefers-color-scheme", "").strip('" ').lower()
    return hint if hint in EDGE_BOTTOM else "dark"


@router.get("/manifest.webmanifest")
def manifest(request: Request):
    data = json.loads(static_path("manifest.webmanifest").read_text(encoding="utf-8"))
    scheme = manifest_scheme(request)
    data["theme_color"] = data["background_color"] = EDGE_BOTTOM[scheme]
    # A browser that knows the dark override (w3c/manifest #1207) follows the phone by itself.
    data["color_scheme_dark"] = {"theme_color": EDGE_BOTTOM["dark"], "background_color": EDGE_BOTTOM["dark"]}
    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache", "Vary": "Cookie, Sec-CH-Prefers-Color-Scheme"})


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


@action("push.on", label="이 기기에서 알림 받기", chat=False, where="/settings#push",
        params={"endpoint": Param("str"), "p256dh": Param("str"), "auth": Param("str"),
                "user_agent": Param("str", required=False)},
        help="알림은 받을 기기에서 직접 켜야 해요: 설정 > 알림.")
def push_on(ctx, endpoint: str, p256dh: str, auth: str, user_agent: str | None = None) -> dict:
    """Keep this device's push subscription (the browser made it; the member allowed notices there)."""
    if not (endpoint.startswith("https://") and p256dh and auth):
        raise ActionError(400, "알림 구독 정보가 올바르지 않아요.")
    push.upsert_subscription(ctx.me, endpoint=endpoint, p256dh=p256dh, auth=auth,
                             user_agent=(user_agent or "")[:300] or None)
    return {"ok": True}


@action("push.off", label="이 기기의 알림 끄기", chat=False, where="/settings#push",
        params={"endpoint": Param("str")}, help="알림은 그 기기에서 직접 꺼야 해요: 설정 > 알림.")
def push_off(ctx, endpoint: str) -> dict:
    if not endpoint:
        raise ActionError(400, "요청 내용을 확인해 주세요.")
    push.delete_subscription(ctx.me, endpoint)
    return {"ok": True}


def _test_told(ctx, args, result) -> dict:
    """What the chat says of a test notice: the four things the 알림 card says (assistant/settings/ui/settings.section.tsx)."""
    if result.get("sent"):
        return {"text": "테스트 알림을 보냈어요."}
    if result.get("removed"):
        return {"text": "만료된 구독을 지웠어요. 알림을 다시 켜 주세요.", "url": "/settings#push"}
    if result.get("failed"):
        return {"text": "알림을 보내지 못했어요. 잠시 뒤에 다시 시도하세요."}
    return {"text": "등록된 기기가 없어요. 알림을 먼저 켜 주세요.", "url": "/settings#push"}


@action("push.test", label="알림 시험 보내기", confirm="none", where="/settings#push",
        describe=lambda ctx, args: "알림을 켠 기기로 시험 알림을 보내요.",
        help="알림이 잘 오는지 시험 알림을 보낼 때.", outcome=_test_told)
def push_test_send(ctx) -> dict:
    """One notice to every device of the member: {sent, removed, failed}."""
    return push.send_push(ctx.me, {"title": "life 알림 확인",
                                   "body": "알림이 잘 도착했어요.\n아침 브리핑은 이렇게 할 일과 혜택을 몇 줄 보여 드려요.",
                                   "url": "/settings", "tag": "test"})


@router.post("/api/push/subscribe")
def push_subscribe(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """{endpoint, keys: {p256dh, auth}}: what the browser's subscription.toJSON() gives."""
    data = as_dict(payload) or {}
    keys = as_dict(data.get("keys")) or {}
    args = {"endpoint": data.get("endpoint"), "p256dh": keys.get("p256dh"), "auth": keys.get("auth"),
            "user_agent": request.headers.get("user-agent")}
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "push.on", args)


@router.post("/api/push/unsubscribe")
def push_unsubscribe(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "push.off", {"endpoint": (as_dict(payload) or {}).get("endpoint")})


@router.post("/api/push/test")
def push_test(request: Request, me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "push.test")
