"""A built app's addresses: its page (its own screen in a frame, or the basic screen), its records, its server code
(actions, jobs, accounts) and what is done to the app itself (보관, 지우기, 되살리기, 완전히 지우기, 같이 쓰기, 알림).

docs/impl/22-tools-appkit.md "Pages and API"."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.core import actions, config, registry
from life.core import family as family_repo
from life.core.actions import ActionError
from life.core.context import Ctx
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.web import server
from life.core.web.server import (as_dict, bad_request, error_page, json_error, me_db, member_of, policy_db,
                                  theme_of, values_of)
from life.tools.appkit import actions as app_actions  # registers the app.* actions
from life.tools.appkit import api as app_api
from life.tools.appkit import code as app_code
from life.tools.appkit import jobs as app_jobs
from life.tools.appkit import repo as app_repo
from life.tools.appkit import report as app_report
from life.tools.appkit import runner as app_runner
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec
from life.tools.appkit import store as app_store
from life.tools.appkit import views as app_views

router = APIRouter()

def app_bar(request: Request, policy, me, row: dict, *, basic: bool, count: int, members: list[dict]) -> dict:
    """What ui/appbar.tsx draws: the app, its menu's lines, who may do what."""
    spec = row["spec"]
    is_owner = row["owner_id"] == member_of(request)["id"]
    return {"app": {"id": row["id"], "name": row["name"], "status": row["status"], "remind": row["remind"],
                    "shared": row["shared"], "has_prev": bool(row.get("prev_spec"))},
            "color": spec.get("color") or "green", "icon": spec.get("icon"),
            "has_code": bool(spec.get("jobs") or spec.get("accounts") or spec.get("actions")),
            "has_screen": bool(row.get("screen_html")), "basic": basic,
            "menu_links": [{"label": l.get("label"), "url": l.get("url"), "count": l.get("count")}
                           for l in registry.app_links(Ctx.of(request, me, policy), row)],
            "is_owner": is_owner,
            "owner_name": next((m["name"] for m in members if m["id"] == row["owner_id"]), ""),
            "family_size": sum(1 for m in members if m["status"] == "active"),
            "purge_text": app_actions.purge_warning(row, count) if is_owner else "",  # the menu's 완전히 지우기
            "fix_say": f"{row['name']} 앱 고쳐줘: ", "finish_say": f"{row['name']} 마무리해줘"}


def _section(section: dict, names: dict, shared: bool) -> dict:
    """A section of the basic screen as ui/app.page.tsx draws it (its rows without their raw values)."""
    return {"key": section["key"], "label": section["label"], "single": section["single"],
            "more": section["more"], "fed_by": section["fed_by"], "form": section["form"],
            "editing": {"id": section["editing"]["id"]} if section.get("editing") else None,
            "rows": [{"id": r["id"], "cells": r["cells"],
                      "by": names.get(r["member_id"]) if shared and r.get("member_id") else None}
                     for r in section["rows"]]}


@router.get("/apps/{app_id}")
def app_page(app_id: int, request: Request, edit: int | None = None, view: str | None = None,
             policy=Depends(policy_db), me=Depends(me_db)):
    """An app: its own screen in a frame, or the basic screen (records as lists) before it
    has one, when asked (?view=basic) and to edit a record there."""
    row = app_repo.get_app(me, app_id)
    if row is None:
        return error_page(request, 404, "그 앱을 찾을 수 없어요.")
    spec = row["spec"]
    members = family_repo.list_members(me, active_only=False)
    count = app_repo.count_records(me, app_id)
    title = f"{row['name']} · life"
    if row.get("screen_html") and row["status"] == "active" and view != "basic" and edit is None:
        bar = app_bar(request, policy, me, row, basic=False, count=count, members=members)
        return server.page(request, "app_screen", {
            "bar": bar, "sandbox": app_screen.FRAME_SANDBOX,
            "version": app_screen.version(spec, row["screen_html"])}, title=title, tab="apps", app_mode=True)
    today = config.today_local()
    records = app_repo.list_records(me, app_id)
    editing = next((r for r in records if r["id"] == edit), None) if edit is not None else None
    names = {m["id"]: m["name"] for m in members}
    archived = row["status"] == "archived"
    return server.page(request, "app", {
        "bar": app_bar(request, policy, me, row, basic=True, count=count, members=members), "count": count,
        "finished_at": row.get("finished_at") if archived else None,
        "summary": row.get("summary") if archived else None,
        "sections": [_section(s, names, row["shared"]) for s in app_views.form_sections(spec, records, editing)],
        "links": [{k: l[k] for k in ("index", "what", "total_text", "label", "current")}
                  for l in app_views.link_suggestions(spec, records, profile_repo.get_profile(me), today=today)],
        "describe": app_spec.describe(spec)}, title=title, tab="apps", app_mode=True)


@router.get("/apps/{app_id}/frame")
def app_frame(app_id: int, request: Request, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None or not row.get("screen_html"):
        return error_page(request, 404, "그 앱의 화면을 찾을 수 없어요.")
    return app_screen.frame_response(row["spec"], row["screen_html"], preview=False, theme=theme_of(request))


# ---- JSON API ----


def _active_app(me, app_id: int):
    row = app_repo.get_app(me, app_id)
    return row if row is not None and row["status"] == "active" else None


def _first_collection(spec: dict) -> str:
    return spec["collections"][0]["key"]


# ---- an app's server code: actions, jobs, accounts (docs/impl/22-tools-appkit.md "Server code") ----


@router.post("/api/apps/{app_id}/call/{func}")
def app_call(request: Request, app_id: int, func: str, payload: Any = Body(default=None), me=Depends(me_db)):
    """life.call(func, args) from the app's screen: one of the spec's actions, run now for the member."""
    row = _active_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    if not any(a["key"] == func for a in row["spec"].get("actions") or []):
        return bad_request("이 앱에 그런 기능은 없어요.")
    args = (as_dict(payload) or {}).get("args") or {}
    if not isinstance(args, dict):
        return bad_request("기능에 넘길 값이 올바르지 않아요.")
    result = app_runner.run(row, func, member_id=member_of(request)["id"], args=args)
    if not result.get("ok"):
        return json_error(500, result.get("error") or "기능을 실행하지 못했어요.")
    return {"ok": True, "result": result.get("result")}


@router.post(app_api.PATH + "{op}")
def app_api_call(request: Request, op: str, payload: Any = Body(default=None)):
    """An app's container reaching life for one run (tools/appkit/api.py). Never through the tunnel."""
    if request.headers.get("cf-connecting-ip"):
        return json_error(403, "허용되지 않은 요청이에요.")
    auth = request.headers.get("authorization") or ""
    session = app_api.find(auth[7:] if auth.startswith("Bearer ") else None)
    if session is None:
        return json_error(401, "실행 토큰이 없거나 끝났어요.")
    try:
        return {"value": app_api.answer(session, op, payload)}
    except app_api.Refused as exc:
        return json_error(exc.status, str(exc), kind=exc.kind)


@router.get("/api/apps/{app_id}/jobs")
def app_jobs_list(app_id: int, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    return {"jobs": app_jobs.jobs_view(row), "has_code": app_code.read_code(app_id) is not None}


@router.post("/api/apps/{app_id}/jobs/{job_key}/run")
def app_job_run(request: Request, app_id: int, job_key: str, me=Depends(me_db)):
    """지금 실행 (also restarts a job that stopped after three failures, when it succeeds)."""
    return actions.run(Ctx.of(request, me), "app.job_run", {"app_id": app_id, "job_key": job_key})


@router.get("/api/apps/{app_id}/accounts")
def app_accounts(request: Request, app_id: int, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    return {"accounts": app_code.accounts_view(member_of(request)["id"], row)}


@router.post("/api/apps/{app_id}/accounts/{key}")
def app_account_set(request: Request, app_id: int, key: str, payload: Any = Body(default=None),
                    me=Depends(me_db)):
    """The member's own values for one account of the app (kept under secrets; never shown again)."""
    actions.run(Ctx.of(request, me), "app.account_set",
                {"app_id": app_id, "key": key, "values": values_of(payload)})
    return {"ok": True}


@router.post("/api/apps/{app_id}/accounts/{key}/delete")
def app_account_delete(request: Request, app_id: int, key: str, me=Depends(me_db)):
    actions.run(Ctx.of(request, me), "app.account_delete", {"app_id": app_id, "key": key})
    return {"ok": True}


@router.get("/api/apps/{app_id}/records")
def record_list(app_id: int, collection: str | None = None, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    try:
        key = app_spec.collection(row["spec"], collection or _first_collection(row["spec"]))["key"]
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"records": [app_store.record_view(r) for r in app_repo.list_records(me, app_id, key)]}


@router.post("/api/apps/{app_id}/records")
def record_add(app_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    row = _active_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    data = as_dict(payload)
    values = values_of(payload)
    if values is None:
        return bad_request()
    try:
        record = app_store.add(me, row, data.get("collection") or _first_collection(row["spec"]), values)
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"ok": True, "id": record["id"], "record": record}


@router.post("/api/apps/{app_id}/records/{record_id}")
def record_update(app_id: int, record_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    """Change a record: all its values, or with "merge": true only the given ones (null empties)."""
    row = _active_app(me, app_id)
    record = app_repo.get_record(me, record_id)
    if row is None or record is None or record["app_id"] != app_id:
        return json_error(404, "그 기록을 찾을 수 없어요.")
    data = as_dict(payload)
    values = values_of(payload)
    if values is None or not isinstance(data.get("merge", False), bool):
        return bad_request()
    try:
        saved = app_store.update(me, row, record, values, merge=data.get("merge", False))
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"ok": True, "record": saved}


@router.get("/api/apps/{app_id}/single/{collection}")
def single_get(app_id: int, collection: str, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    try:
        current = app_store.get_single(me, row, collection)
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"values": (current or {}).get("values") or {}, "id": (current or {}).get("id")}


@router.post("/api/apps/{app_id}/single/{collection}")
def single_set(app_id: int, collection: str, payload: Any = Body(default=None), me=Depends(me_db)):
    row = _active_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    values = values_of(payload)
    if values is None:
        return bad_request()
    try:
        record = app_store.set_single(me, row, collection, values)
    except app_spec.SpecError as exc:
        return bad_request(str(exc))
    return {"ok": True, "record": record}


@router.post("/api/apps/{app_id}/records/{record_id}/delete")
def record_delete(app_id: int, record_id: int, me=Depends(me_db)):
    record = app_repo.get_record(me, record_id)
    if _active_app(me, app_id) is None or record is None or record["app_id"] != app_id:
        return json_error(404, "그 기록을 찾을 수 없어요.")
    app_repo.delete_record(me, record_id)
    return {"ok": True}


# ---- the app as a whole: each address is one action (life.tools.appkit.actions), which checks who may ----


def _field(payload: Any, name: str) -> Any:
    return (as_dict(payload) or {}).get(name)


@router.post("/api/apps/{app_id}/status")
def app_status(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    status = _field(payload, "status")
    if status not in ("active", "archived"):
        return bad_request()
    actions.run(Ctx.of(request, me), "app.archive" if status == "archived" else "app.activate", {"app_id": app_id})
    return {"ok": True}


@router.post("/api/apps/{app_id}/delete")
def app_delete(app_id: int, request: Request, me=Depends(me_db)):
    done = actions.run(Ctx.of(request, me), "app.delete", {"app_id": app_id})
    return {"ok": True, "kept": done["kept"]}


@router.post("/api/apps/{app_id}/restore")
def app_restore(app_id: int, request: Request, me=Depends(me_db)):
    actions.run(Ctx.of(request, me), "app.restore", {"app_id": app_id})
    return {"ok": True}


@router.post("/api/apps/{app_id}/purge")
def app_purge(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """Body {"name": ...}: the app's name as its maker typed it."""
    try:
        done = actions.run(Ctx.of(request, me), "app.purge", {"app_id": app_id}, typed=_field(payload, "name"))
    except ActionError as exc:
        if exc.status == 400:  # the name typed is not the app's: said in this address's own words
            raise ActionError(400, "앱 이름을 그대로 적어 주세요.") from None
        raise
    return {"ok": True, "removed": done["removed"]}


@router.post("/api/apps/{app_id}/share")
def app_share(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    shared = _field(payload, "shared")
    actions.run(Ctx.of(request, me), "app.share", {"app_id": app_id, "shared": shared})
    return {"ok": True, "shared": shared}


@router.post("/api/apps/{app_id}/remind")
def app_remind(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    on = _field(payload, "on")
    actions.run(Ctx.of(request, me), "app.remind", {"app_id": app_id, "on": on})
    return {"ok": True, "remind": on}


@router.post("/api/apps/{app_id}/undo")
def app_undo(app_id: int, request: Request, me=Depends(me_db)):
    actions.run(Ctx.of(request, me), "app.undo", {"app_id": app_id})
    return {"ok": True}


@router.post("/api/apps/{app_id}/links/{index}")
def app_link(app_id: int, index: int, me=Depends(me_db)):
    row = _active_app(me, app_id)
    links = (row or {}).get("spec", {}).get("links") or []
    if row is None or not 0 <= index < len(links):
        return json_error(404, "그 연결을 찾을 수 없어요.")
    link = links[index]
    total = app_views.link_total(row["spec"], link, app_repo.list_records(me, app_id),
                                 today=config.today_local())
    try:
        value = fields.validate_value(link["profile_field"], total)
    except (ValueError, KeyError):
        return bad_request("프로필에 넣을 수 없는 값이에요.")
    new_hash = profile_repo.set_profile_values(me, {link["profile_field"]: value}, source="app")
    return {"ok": True, "value": value, "profile_hash": new_hash}


def _settings(ctx, request) -> dict:
    return {"archived_apps": app_repo.list_apps(ctx.me, status="archived"),
            "deleted_apps": [{**a, "count": app_repo.count_records(ctx.me, a["id"]),
                              "is_owner": a["owner_id"] == ctx.member_id}
                             for a in app_repo.list_apps(ctx.me, status=None, deleted=True)]}


registry.add_settings_section("archived", 100, _settings)
registry.add_settings_section("deleted", 110)
registry.add_worker(app_jobs.start_worker)
registry.on_startup(app_actions.sweep_purged)
registry.add_report_provider(app_report.build_all)
