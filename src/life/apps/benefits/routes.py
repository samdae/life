"""정부 혜택: its pages (the briefing, an item, 내 혜택, the judging questions, 걸러낸 것, the benefits that relate to an app)
and what the member does on them (marking an item, answering a question, folding a kind, running the daily job).

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

import json
import logging
import threading
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.apps.benefits import report, views
from life.apps.benefits.app import APP
from life.apps.benefits.pipeline import arrange, classify, daily
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.repo import runs as runs_repo
from life.apps.benefits.views import (DEFAULT_SNOOZE_DAYS, FILTERED_PER_CATEGORY, JOB_LABELS, MAX_AGAIN_DAYS,
                                      MAX_QUESTION_CHARS, RUN_STATUS_LABELS, RUN_STEPS, STATE_VALUES)
from life.core import config, registry
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web import server
from life.core.web.server import as_dict, bad_request, error_page, json_error, me_db, member_of, policy_db, render
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo

log = logging.getLogger("life.web")
router = APIRouter()

server.template_globals(STEP_LABELS=views.STEP_LABELS, RUN_STEPS=RUN_STEPS, DOMAIN_LABELS=views.DOMAIN_LABELS,
                        USE_LABELS=views.USE_LABELS, USE_BADGES=views.USE_BADGES, AGAIN_DAYS=views.AGAIN_DAYS,
                        use_action=arrange.use_action)


def _run_daily(steps):
    if steps is None:
        return daily.run_daily()
    return daily.run_daily(steps=list(steps))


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


# ---- JSON API ----


@router.post("/api/items/{item_id}/state")
def item_state(item_id: int, payload: Any = Body(default=None), policy=Depends(policy_db),
               me=Depends(me_db)):
    data = as_dict(payload)
    if data is None or "state" not in data:
        return bad_request()
    state = data["state"]
    if state is not None and state not in STATE_VALUES:
        return bad_request("알 수 없는 상태예요.")
    if policy_repo.get_item(policy, item_id) is None:
        return json_error(404, "그 항목을 찾을 수 없어요.")
    snooze_until = until = None
    if state == "later":
        days = data.get("snooze_days", DEFAULT_SNOOZE_DAYS)
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
            return bad_request("미룰 날수는 1일에서 365일 사이여야 해요.")
        snooze_until = (config.today_local() + timedelta(days=days)).isoformat()
    elif state == "done" and data.get("again_days") is not None:
        days = data["again_days"]
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_AGAIN_DAYS:
            return bad_request(f"다시 보일 날수는 1일에서 {MAX_AGAIN_DAYS}일 사이여야 해요.")
        until = (config.today_local() + timedelta(days=days)).isoformat()
    elif state == "using":
        if "until" in data:
            raw = data["until"]
            if raw is not None and not isinstance(raw, str):
                return bad_request("끝나는 날을 확인해 주세요.")
            until = classify.normalize_until(raw) if raw else None
            if raw and until is None:
                return bad_request("끝나는 날은 2027-03-31이나 2027-03처럼 적어 주세요.")
        else:
            match = benefit_repo.latest_match_for_item(me, item_id)
            until = ((match or {}).get("tags") or {}).get("until")
    benefit_repo.set_item_state(me, item_id, state, snooze_until=snooze_until, until_day=until)
    return {"ok": True, "snooze_until": snooze_until, "until": until}


@router.post("/api/kinds/{kind}")
def kind_hidden(kind: str, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    if data is None or not isinstance(data.get("hidden"), bool):
        return bad_request()
    if kind not in classify.HIDEABLE_KINDS:
        return bad_request("접을 수 없는 종류예요.")
    return {"ok": True, "hidden": classify.set_kind_hidden(me, kind, data["hidden"])}


@router.post("/api/questions/{question_id}/answer")
def question_answer(question_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
    data = as_dict(payload)
    if data is None or "value" not in data:
        return bad_request()
    question = benefit_repo.get_question(me, question_id)
    if question is None:
        return json_error(404, "그 질문을 찾을 수 없어요.")
    if question["status"] != "open":
        return json_error(409, "이미 처리한 질문이에요.")
    value = data["value"]
    key = question["field_key"]
    if key is not None:
        if key not in fields.FIELD_BY_KEY:
            return bad_request("이 질문은 지금 답할 수 없어요. 건너뛰기를 눌러 주세요.")
        try:
            value = fields.validate_value(key, value)
        except ValueError as exc:
            return bad_request(str(exc))
        if value is None:
            return bad_request("값을 입력해 주세요. 모르면 건너뛰기를 누르세요.")
    else:
        if not isinstance(value, str) or not value.strip():
            return bad_request("답을 입력해 주세요.")
        value = value.strip()
        if len(value) > MAX_QUESTION_CHARS:
            return bad_request(f"{MAX_QUESTION_CHARS}자 이내로 입력해 주세요.")
    benefit_repo.answer_question(me, question_id, value)
    return {"ok": True, "profile_hash": profile_repo.profile_hash(me)}


@router.post("/api/questions/{question_id}/dismiss")
def question_dismiss(question_id: int, me=Depends(me_db)):
    question = benefit_repo.get_question(me, question_id)
    if question is None:
        return json_error(404, "그 질문을 찾을 수 없어요.")
    benefit_repo.dismiss_question(me, question_id)
    return {"ok": True}


# ---- run ----

_run_lock = threading.Lock()
_run_thread: threading.Thread | None = None


@router.post("/api/run")
def run_start(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    global _run_thread
    if not member_of(request)["is_admin"]:  # it spends the model quota of the whole family
        return json_error(403, "관리자만 실행할 수 있어요.")
    data = as_dict(payload) or {}
    steps = data.get("steps")
    if steps is not None:
        if (not isinstance(steps, list) or not steps
                or any(s not in RUN_STEPS for s in steps)):
            return bad_request("실행할 단계를 확인해 주세요.")
    with _run_lock:
        if (_run_thread is not None and _run_thread.is_alive()) \
                or runs_repo.has_running_run(me, "daily"):
            return {"started": False}

        def target():
            try:
                _run_daily(steps)
            except Exception:  # noqa: BLE001
                log.exception("manual run failed")

        _run_thread = threading.Thread(target=target, name="life-run", daemon=True)
        _run_thread.start()
    return {"started": True}


@router.get("/api/run/status")
def run_status(me=Depends(me_db)):
    return {"running": runs_repo.has_running_run(me, "daily"),
            "runs": runs_repo.list_runs(me, limit=10)}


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
