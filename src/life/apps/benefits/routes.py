"""정부 혜택: its pages (the briefing, an item, 내 혜택, the judging questions, 걸러낸 것, the benefits that relate to an app)
and the API of what the member does on them (marking an item, answering a question, folding a kind, running the
daily job). Only the HTTP side is here: what a page shows is in views.py, what the member does in actions.py.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.apps.benefits import actions as benefit_actions  # registers the benefit.* actions
from life.apps.benefits import ask, report, runner, views
from life.apps.benefits.app import APP
from life.apps.benefits.pipeline import arrange
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core import actions, config, registry
from life.core.context import Ctx
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web import server
from life.core.web.server import as_dict, error_page, me_db, policy_db, render
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo

router = APIRouter()

server.template_globals(STEP_LABELS=views.STEP_LABELS, RUN_STEPS=views.RUN_STEPS, DOMAIN_LABELS=views.DOMAIN_LABELS,
                        USE_LABELS=views.USE_LABELS, USE_BADGES=views.USE_BADGES, AGAIN_DAYS=views.AGAIN_DAYS,
                        use_action=arrange.use_action)


# ---- pages ----


@router.get("/benefits")
def benefits_home(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """The 정부 혜택 app: the benefits briefing as tiers and categories."""
    briefing, note = views.latest_briefing(me)
    profile_empty = not profile_repo.get_profile(me)
    share = profile_view.share_of(me)
    return views.sys_page(request, "benefits.html", me, "home", note=note, profile_empty=profile_empty,
                     view=views.briefing_view(policy, me, briefing) if briefing else None,
                     wallet=views.wallet_cards(policy, me), share=share,
                     pending=views.pending_count(policy, me) if share["enough"] else 0)


@router.get("/items/{item_id}")
def item_page(item_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    item = policy_repo.get_item(policy, item_id)
    if item is None:
        return error_page(request, 404, "그 항목을 찾을 수 없어요.")
    return views.sys_page(request, "item.html", me, None, sys_back=APP.url, **views.item_view(policy, me, item))


@router.get("/questions")
def questions_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    share = profile_view.share_of(me)
    return views.sys_page(request, "questions.html", me, "questions", cards=views.question_cards(policy, me),
                     share=share, pending=views.pending_count(policy, me) if share["enough"] else 0)


@router.get("/apps/{app_id}/benefits")
def app_benefits(app_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """Benefits related to an app (a project): the matched ones that share its words."""
    row = app_repo.get_app(me, app_id)
    if row is None:
        return error_page(request, 404, "그 앱을 찾을 수 없어요.")
    return render(request, "app_benefits.html", tab="apps", app=row, spec=row["spec"],
                  rows=views.related_benefits(policy, me, row["spec"]), words=project.terms(row["spec"]),
                  profile_empty=not profile_repo.get_profile(me))


@router.get("/wallet")
def wallet_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    cards = views.wallet_cards(policy, me)
    return views.sys_page(request, "wallet.html", me, "wallet", cards=cards, groups=views.wallet_groups(cards),
                  notice_days=config.settings().wallet_notice_days)


@router.get("/filtered")
def filtered_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    return views.sys_page(request, "filtered.html", me, "filtered", **views.filtered_view(policy, me))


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


# ---- the names the shell's API tests use for the run started by hand (runner.py does the work) ----


def _run_daily(steps):
    return runner.run_daily(steps)


runner.work = lambda steps: _run_daily(steps)  # looked up at each run, so a test's replacement is the one called


def __getattr__(name: str):
    if name == "_run_thread":
        return runner.thread()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ---- what the rest of life sees of 정부 혜택 ----

APP.report = report.build
APP.answer_context = ask.context
APP.subjects = ask.subjects
APP.frame = views.frame
registry.add_app_links(views.app_links)
registry.add_settings_section("runs", 70, "_settings_runs.html", views.settings_runs)
registry.add_settings_section("kinds", 90, "_settings_kinds.html", views.settings_kinds)
