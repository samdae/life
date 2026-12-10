"""정부 혜택: its pages (the briefing, an item, 내 혜택, the judging questions, 걸러낸 것, the benefits that relate to an app)
and what the member does on them (marking an item, answering a question, folding a kind, running the daily job).

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.apps.benefits import actions as benefit_actions  # registers the benefit.* actions
from life.apps.benefits import report, runner, views
from life.apps.benefits.app import APP
from life.apps.benefits.pipeline import arrange, classify
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.repo import runs as runs_repo
from life.apps.benefits.views import FILTERED_PER_CATEGORY, JOB_LABELS, RUN_STATUS_LABELS, RUN_STEPS
from life.core import actions, config, registry
from life.core.context import Ctx
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web import server
from life.core.web.server import as_dict, error_page, me_db, policy_db, render
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo

router = APIRouter()

server.template_globals(STEP_LABELS=views.STEP_LABELS, RUN_STEPS=RUN_STEPS, DOMAIN_LABELS=views.DOMAIN_LABELS,
                        USE_LABELS=views.USE_LABELS, USE_BADGES=views.USE_BADGES, AGAIN_DAYS=views.AGAIN_DAYS,
                        use_action=arrange.use_action)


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


# ---- item ----


@router.get("/items/{item_id}")
def item_page(item_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    item = policy_repo.get_item(policy, item_id)
    if item is None:
        return error_page(request, 404, "그 항목을 찾을 수 없어요.")
    body = item.get("body") or {}
    amendments = sorted(body.get("amendments") or [], key=lambda a: a.get("as_of") or "",
                        reverse=True)
    sources = policy_repo.list_item_sources(policy, item_id)
    doc_titles = {s["document_id"]: s["doc_title"] for s in sources}
    evidence = policy_repo.list_evidence(policy, item_id)
    for row in evidence:
        if row["document_id"] not in doc_titles:
            doc = policy_repo.get_document(policy, row["document_id"])
            doc_titles[row["document_id"]] = doc["title"] if doc else ""
        row["doc_title"] = doc_titles[row["document_id"]]
    match = benefit_repo.latest_match_for_item(me, item_id)
    tags = (match or {}).get("tags")
    grade = chips = None
    hidden_kinds: list[str] = []
    grader = views.make_grader(me)
    if grader is not None and tags:
        grade, chips = grader[0](tags), grader[1](tags)
        hidden_kinds = classify.hidden_kinds(me)
    return views.sys_page(request, "item.html", me, None, sys_back=APP.url, item=item, body=body,
                  amendments=amendments, evidence=evidence, sources=sources,
                  versions=policy_repo.list_versions(policy, item_id), match=match,
                  match_stale=views.match_is_stale(me, match, item), use=tags,
                  grade=grade, grade_chips=chips or [], hidden_kinds=hidden_kinds,
                  kind_labels=classify.KIND_LABELS, hideable_kinds=classify.HIDEABLE_KINDS,
                  state=benefit_repo.get_item_states(me).get(item_id),
                  others=views.others_marks(me).get(item_id, []))


# ---- questions ----


@router.get("/questions")
def questions_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    cards = []
    for q in benefit_repo.list_questions(me, status="open"):
        f = fields.FIELD_BY_KEY.get(q["field_key"]) if q["field_key"] else None
        if f is not None and f.derived:
            f = None
        item = policy_repo.get_item(policy, q["item_id"]) if q["item_id"] else None
        cards.append({"q": q, "field": profile_view.field_view(f, None) if f else None,
                      "item_title": item["title"] if item else None})
    share = profile_view.share_of(me)
    return views.sys_page(request, "questions.html", me, "questions", cards=cards, share=share,
                     pending=views.pending_count(policy, me) if share["enough"] else 0)


# ---- the benefits that relate to an app ----


@router.get("/apps/{app_id}/benefits")
def app_benefits(app_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """Benefits related to an app (a project): the matched ones that share its words."""
    row = app_repo.get_app(me, app_id)
    if row is None:
        return error_page(request, 404, "그 앱을 찾을 수 없어요.")
    return render(request, "app_benefits.html", tab="apps", app=row, spec=row["spec"],
                  rows=views.related_benefits(policy, me, row["spec"]), words=project.terms(row["spec"]),
                  profile_empty=not profile_repo.get_profile(me))


# ---- wallet ----


@router.get("/wallet")
def wallet_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    cards = views.wallet_cards(policy, me)
    return views.sys_page(request, "wallet.html", me, "wallet", cards=cards, groups=views.wallet_groups(cards),
                  notice_days=config.settings().wallet_notice_days)


# ---- filtered ----


@router.get("/filtered")
def filtered_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
    """비해당 by category (folded), then what the briefing leaves out although it applies:
    not settled yet, or the application period is over."""
    today = config.today_local().isoformat()

    def current(match):
        item = policy_repo.get_item(policy, match["item_id"])
        if item is None or item["status"] not in policy_repo.CURRENT_STATUSES \
                or match["item_version"] != item["current_version"]:
            return None
        return item

    rows = []
    for match in reversed(benefit_repo.list_matches(me, verdicts=["비해당"])):
        item = current(match)
        if item is not None:
            rows.append({"item": item, "match": match})
    groups = arrange.group_by_category(rows, lambda r: arrange.category_of(r["item"]))
    for g in groups:
        g["more"] = max(0, len(g["rows"]) - FILTERED_PER_CATEGORY)
        g["rows"] = g["rows"][:FILTERED_PER_CATEGORY]
    left_out: dict[str, list[dict]] = {r: [] for r in arrange.LEFT_OUT_REASONS}
    seen: set[int] = set()
    for match in benefit_repo.list_matches(me, verdicts=["해당", "불확실"]):
        item = current(match)
        reason = arrange.left_out_reason(item, today)
        if reason and item["id"] not in seen:
            seen.add(item["id"])
            periods = [a["due_text"] for a in (item["body"].get("actions") or []) if a.get("due_text")]
            left_out[reason].append({"item": item, "match": match, "period": ", ".join(periods)})
    return views.sys_page(request, "filtered.html", me, "filtered", groups=groups, total=len(rows),
                  left_out=[{"reason": k, "rows": v} for k, v in left_out.items() if v])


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


def _related_links(ctx, app_row: dict) -> list[dict]:
    """관련 혜택 in a built app's menu: how many benefits share the app's words."""
    return [{"label": "관련 혜택", "url": f"/apps/{app_row['id']}/benefits",
             "count": len(views.related_benefits(ctx.policy, ctx.me, app_row["spec"]))}]


def _settings_runs(ctx, request) -> dict:
    runs = runs_repo.list_runs(ctx.me, limit=10)
    for run in runs:
        run["status_label"] = RUN_STATUS_LABELS.get(run["status"], run["status"])
        run["job_label"] = JOB_LABELS.get(run["job"], run["job"])
        run["stats_text"] = json.dumps(run.get("stats") or {}, ensure_ascii=False, indent=2)
    return {"runs": runs, "running": runs_repo.has_running_run(ctx.me, "daily")}


def _settings_kinds(ctx, request) -> dict:
    labels = classify.KIND_LABELS
    return {"hidden_kinds": [(k, labels.get(k, k)) for k in classify.hidden_kinds(ctx.me)]}


APP.report = report.build
registry.add_app_links(_related_links)
registry.add_settings_section("runs", 70, "_settings_runs.html", _settings_runs)
registry.add_settings_section("kinds", 90, "_settings_kinds.html", _settings_kinds)
