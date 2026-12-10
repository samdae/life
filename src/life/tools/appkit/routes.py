"""A built app's addresses: its page (its own screen in a frame, or the basic screen), its records, its server code
(actions, jobs, accounts) and what is done to the app itself (보관, 지우기, 되살리기, 완전히 지우기, 같이 쓰기, 알림).

docs/impl/22-tools-appkit.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.core import config, registry
from life.core import family as family_repo
from life.core.context import Ctx
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.web import fmt, server
from life.core.web.server import (as_dict, bad_request, error_page, json_error, me_db, member_of, policy_db, render,
                                  theme_of, values_of)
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

server.template_globals(frame_sandbox=app_screen.FRAME_SANDBOX)


def _form(coll: dict, values: dict, *, fill_today: bool) -> list[dict]:
    today = config.today_local().isoformat()
    form = []
    for f in coll["fields"]:
        value = values.get(f["key"])
        if value is None and f["type"] == "date" and fill_today:
            value = today
        form.append({**f, "value": value,
                     "text": "" if value is None or f["type"] == "bool" else
                     (fmt.group_int(value) if f["type"] == "money" else str(value))})
    return form


@router.get("/apps/{app_id}")
def app_page(app_id: int, request: Request, edit: int | None = None, view: str | None = None,
             policy=Depends(policy_db), me=Depends(me_db)):
    """An app: its own screen in a frame, or the basic screen (records as lists) before it
    has one, when asked (?view=basic) and to edit a record there."""
    row = app_repo.get_app(me, app_id)
    if row is None:
        return error_page(request, 404, "그 앱을 찾을 수 없어요.")
    spec = row["spec"]
    has_screen = bool(row.get("screen_html"))
    members = family_repo.list_members(me, active_only=False)
    owner_name = next((m["name"] for m in members if m["id"] == row["owner_id"]), "")
    common = {"app": row, "spec": spec, "has_screen": has_screen, "app_mode": True,
              "fix_say": f"{row['name']} 앱 고쳐줘: ", "finish_say": f"{row['name']} 마무리해줘",
              "menu_links": registry.app_links(Ctx.of(request, me, policy), row),
              "is_owner": row["owner_id"] == member_of(request)["id"], "owner_name": owner_name,
              "family_size": sum(1 for m in members if m["status"] == "active"),
              "member_names": {m["id"]: m["name"] for m in members}}
    if has_screen and row["status"] == "active" and view != "basic" and edit is None:
        return render(request, "app_screen.html", tab="apps", sandbox=app_screen.FRAME_SANDBOX, **common)
    today = config.today_local()
    records = app_repo.list_records(me, app_id)
    editing = next((r for r in records if r["id"] == edit), None) if edit is not None else None
    sections = []
    for section in app_views.basic_sections(spec, records):
        coll = app_spec.collection(spec, section["key"])
        if editing is not None and (editing.get("collection") or app_spec.MAIN) == coll["key"]:
            section["form"] = _form(coll, editing.get("values") or {}, fill_today=False)
            section["editing"] = editing
        elif coll["single"]:
            current = section["rows"][0]["values"] if section["rows"] else {}
            section["form"] = _form(coll, current, fill_today=False)
        else:
            section["form"] = _form(coll, {}, fill_today=True)
        section["fed_by"] = coll.get("fed_by") or ""
        sections.append(section)
    return render(request, "app.html", tab="apps", sections=sections, editing=editing, basic=True,
                  links=app_views.link_suggestions(spec, records, profile_repo.get_profile(me), today=today),
                  describe=app_spec.describe(spec), count=len(records), **common)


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


# ---- an app's server code: actions, jobs, accounts (docs/APP_CONTAINER.md 4) ----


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


@router.get("/api/apps/{app_id}/jobs")
def app_jobs_list(app_id: int, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    return {"jobs": app_jobs.jobs_view(row), "has_code": app_code.read_code(app_id) is not None}


@router.post("/api/apps/{app_id}/jobs/{job_key}/run")
def app_job_run(request: Request, app_id: int, job_key: str, me=Depends(me_db)):
    """지금 실행 (also restarts a job that stopped after three failures, when it succeeds)."""
    row = _active_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    if not any(j["key"] == job_key for j in row["spec"].get("jobs") or []):
        return bad_request("이 앱에 그런 자동 작업은 없어요.")
    result = app_jobs.run_job(row, job_key, member_of(request)["id"], manual=True)
    return {"ok": bool(result.get("ok")), "error": result.get("error"), "result": result.get("result"),
            "logs": (result.get("logs") or [])[-20:]}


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
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    account = next((a for a in row["spec"].get("accounts") or [] if a["key"] == key), None)
    if account is None:
        return bad_request("이 앱에 그런 계정은 없어요.")
    try:
        app_code.write_account(member_of(request)["id"], app_id, account, (as_dict(payload) or {}).get("values"))
    except ValueError as exc:
        return bad_request(str(exc))
    return {"ok": True}


@router.post("/api/apps/{app_id}/accounts/{key}/delete")
def app_account_delete(request: Request, app_id: int, key: str, me=Depends(me_db)):
    row = app_repo.get_app(me, app_id)
    if row is None or not any(a["key"] == key for a in row["spec"].get("accounts") or []):
        return json_error(404, "그 계정을 찾을 수 없어요.")
    app_code.delete_account(member_of(request)["id"], app_id, key)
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


@router.post("/api/apps/{app_id}/status")
def app_status(app_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    status = data.get("status") if data else None
    if status not in ("active", "archived"):
        return bad_request()
    if app_repo.get_app(me, app_id) is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    app_repo.set_app_status(me, app_id, status)
    return {"ok": True}


@router.post("/api/apps/{app_id}/delete")
def app_delete(app_id: int, request: Request, me=Depends(me_db)):
    """Delete an archived app: it leaves every list and page, its records stay for the chat's
    lookups, and settings can restore or purge it. Only the one who made it."""
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    if row["owner_id"] != member_of(request)["id"]:
        return json_error(403, "앱을 만든 사람만 지울 수 있어요.")
    if row["status"] != "archived":
        return json_error(409, "보관한 앱만 지울 수 있어요. 먼저 보관해 주세요.")
    return {"ok": True, "kept": app_repo.delete_app(me, app_id)}


def _deleted_app_of_owner(me, request: Request, app_id: int):
    row = app_repo.get_app(me, app_id, deleted=True)
    if row is None:
        return None, json_error(404, "그 앱을 찾을 수 없어요.")
    if row["owner_id"] != member_of(request)["id"]:
        return None, json_error(403, "앱을 만든 사람만 할 수 있어요.")
    return row, None


@router.post("/api/apps/{app_id}/restore")
def app_restore(app_id: int, request: Request, me=Depends(me_db)):
    """Bring a deleted app back to the archive."""
    row, error = _deleted_app_of_owner(me, request, app_id)
    if error is not None:
        return error
    app_repo.restore_deleted_app(me, app_id)
    return {"ok": True}


@router.post("/api/apps/{app_id}/purge")
def app_purge(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """Remove a deleted app and all its records for good. The owner types its name."""
    row, error = _deleted_app_of_owner(me, request, app_id)
    if error is not None:
        return error
    data = as_dict(payload)
    name = data.get("name") if data else None
    if not isinstance(name, str) or name.strip() != row["name"]:
        return bad_request("앱 이름을 그대로 적어 주세요.")
    return {"ok": True, "removed": app_repo.purge_app(me, app_id)}


@router.post("/api/apps/{app_id}/share")
def app_share(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """같이 쓰기 / 나만: whether the whole family sees the app. Only the one who made it."""
    data = as_dict(payload)
    shared = data.get("shared") if data else None
    if not isinstance(shared, bool):
        return bad_request()
    row = app_repo.get_app(me, app_id)
    if row is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    if row["owner_id"] != member_of(request)["id"]:
        return json_error(403, "앱을 만든 사람만 바꿀 수 있어요.")
    app_repo.set_app_shared(me, app_id, shared)
    return {"ok": True, "shared": shared}


@router.post("/api/apps/{app_id}/remind")
def app_remind(app_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    on = data.get("on") if data else None
    if not isinstance(on, bool):
        return bad_request()
    if _active_app(me, app_id) is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    app_repo.set_app_remind(me, app_id, on)
    return {"ok": True, "remind": on}


@router.post("/api/apps/{app_id}/undo")
def app_undo(app_id: int, me=Depends(me_db)):
    if _active_app(me, app_id) is None:
        return json_error(404, "그 앱을 찾을 수 없어요.")
    if not app_repo.undo_app_spec(me, app_id):
        return json_error(409, "되돌릴 이전 설계가 없어요.")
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
            "deleted_apps": [{**a, "count": len(app_repo.list_records(ctx.me, a["id"])),
                              "is_owner": a["owner_id"] == ctx.member_id}
                             for a in app_repo.list_apps(ctx.me, status=None, deleted=True)]}


registry.add_settings_section("archived", 100, "_settings_archived.html", _settings)
registry.add_settings_section("deleted", 110, "_settings_deleted.html", script="apps-settings.js")
registry.add_worker(app_jobs.start_worker)
registry.add_report_provider(app_report.build_all)
