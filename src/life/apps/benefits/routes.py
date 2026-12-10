"""정부 혜택: its pages (the briefing, an item, 내 혜택, the judging questions, 걸러낸 것, the benefits that relate to an app)
and the API of what the member does on them (marking an item, answering a question, folding a kind, running the
daily job). Only the HTTP side is here: what a page shows is in views.py, what the member does in actions.py.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.apps.benefits import actions as benefit_actions  # registers the benefit.* actions
from life.apps.benefits import ask, report, views
from life.apps.benefits.app import APP
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core import actions, registry
from life.core.context import Ctx
from life.core.web import server
from life.core.web.server import as_dict, error_page, me_db, policy_db
from life.tools.appkit import repo as app_repo

router = APIRouter()

# ---- pages ----


@router.get("/benefits")
def benefits_home(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """The 정부 혜택 app: the benefits briefing as tiers and categories."""
    return server.page(request, "benefits", views.benefits_page(policy, me), title="정부 혜택 · life", **views.SHELL)


@router.get("/items/{item_id}")
def item_page(item_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    item = policy_repo.get_item(policy, item_id)
    if item is None:
        return error_page(request, 404, "그 항목을 찾을 수 없어요.")
    return server.page(request, "item", views.item_page(policy, me, item), title=f"{item['title']} · life",
                       **views.SHELL)


@router.get("/questions")
def questions_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    return server.page(request, "questions", views.questions_page(policy, me), title="질문 · life", **views.SHELL)


@router.get("/apps/{app_id}/benefits")
def app_benefits(app_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """Benefits related to an app (a project): the matched ones that share its words."""
    row = app_repo.get_app(me, app_id)
    if row is None:
        return error_page(request, 404, "그 앱을 찾을 수 없어요.")
    return server.page(request, "app_benefits", views.app_benefits_page(policy, me, row),
                       title=f"{row['name']} 관련 혜택 · life", tab="apps")


@router.get("/wallet")
def wallet_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    return server.page(request, "wallet", views.wallet_page(policy, me), title="내 혜택 · life", **views.SHELL)


@router.get("/filtered")
def filtered_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    return server.page(request, "filtered", views.filtered_page(policy, me), title="걸러낸 것 · life", **views.SHELL)


# ---- JSON API: each route hands its request to an action (actions.py), which checks and does it ----


@router.post("/api/items/{item_id}/state")
def item_state(item_id: int, request: Request, payload: Any = Body(default=None), policy=Depends(policy_db),
               me=Depends(me_db)):
    data = as_dict(payload) or {}
    args = {"item_id": item_id, **{k: data[k] for k in ("snooze_days", "again_days") if k in data}}
    if "state" in data:  # null takes the mark off
        args["state"] = benefit_actions.CLEAR if data["state"] is None else data["state"]
    if "until" in data:  # null: in use with no last day
        args["until"] = "" if data["until"] is None else data["until"]
    return actions.run(Ctx.of(request, me, policy), "benefit.state", args)


@router.post("/api/kinds/{kind}")
def kind_hidden(kind: str, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload) or {}
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "benefit.kind_hide", {"kind": kind, "hidden": data.get("hidden")})


@router.post("/api/questions/{question_id}/answer")
def question_answer(question_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "benefit.answer", {"question_id": question_id, "answer": as_dict(payload)})


@router.post("/api/questions/{question_id}/dismiss")
def question_dismiss(question_id: int, request: Request, me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "benefit.dismiss_question", {"question_id": question_id})


@router.post("/api/run")
def run_start(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload) or {}
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "benefit.run", {"steps": data.get("steps")})


@router.get("/api/run/status")
def run_status(me=Depends(me_db)):
    return {"running": runs_repo.has_running_run(me, "daily"),
            "runs": runs_repo.list_runs(me, limit=10)}


# ---- what the rest of life sees of 정부 혜택 ----

APP.report = report.build
APP.answer_context = ask.context
APP.subjects = ask.subjects
APP.frame = views.frame
registry.add_app_links(views.app_links)
registry.add_settings_section("runs", 70, views.settings_runs)
registry.add_settings_section("kinds", 90, views.settings_kinds)
