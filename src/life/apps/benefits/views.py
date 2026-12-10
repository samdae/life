"""정부 혜택 as its pages show it: the briefing as tiers and categories, the benefits in use, an item, the judging
questions, what was filtered out, the benefits that relate to an app, its cards of 설정, and the frame of the
app's pages (ui/sysapp.frame.tsx). The briefing and the chat read the first ones too.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any

from fastapi import Request

from life.apps.benefits.app import APP
from life.apps.benefits.pipeline import arrange, brief, classify
from life.apps.benefits.pipeline import match as match_mod
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core import config
from life.core import family as family_repo
from life.core.db import util as db_util
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web import fmt
from life.tools.appkit import project

log = logging.getLogger("life.web")

RUN_STEPS = ("collect", "parse", "extract", "point", "match", "brief", "push")
STEP_LABELS = {
    "collect": "문서 수집", "parse": "문서 읽기", "extract": "항목 추출", "point": "관심사 정리",
    "match": "해당 여부 판정", "brief": "브리핑 만들기", "push": "알림 보내기",
}
DOMAIN_LABELS = {"tax": "세금", "benefit": "지원금·복지", "realestate": "부동산·대출",
                 "business": "사업자"}
RUN_STATUS_LABELS = {"running": "실행 중", "ok": "완료", "partial": "일부만 완료", "error": "오류"}
JOB_LABELS = {"daily": "매일 실행"}
STATE_VALUES = ("done", "ignored", "later", "using")
MAX_QUESTION_CHARS = 2000
DEFAULT_SNOOZE_DAYS = 7
MAX_SNOOZE_DAYS = 365
MAX_AGAIN_DAYS = 730
FILTERED_PER_CATEGORY = 80  # newest first; older 비해당 rows of a big category are not listed
AGAIN_DAYS = 330  # 올해 함: a yearly step comes back after this many days
USE_LABELS = {"once": "한 번 신청하면 끝", "repeat": "쓸 때마다 받는 혜택", "ongoing": "계속 받는 혜택",
              "yearly": "해마다 하는 일"}
USE_BADGES = {k: v for k, v in USE_LABELS.items() if k != "once"}


def pending_count(policy_conn, me_conn) -> int:
    """Items waiting for a verdict. Zero (banner hidden) when the judging cannot answer."""
    try:
        return int(match_mod.pending_count(policy_conn, me_conn) or 0)
    except Exception as exc:  # noqa: BLE001
        log.debug("pending_count unavailable: %s", exc)
        return 0


def make_grader(me):
    """(grade_of(tags, category), chips_of(tags, category)) with the hidden kinds and profile of
    now (its 관심 분야 make a benefit of those categories one of interest)."""
    profile = profile_repo.get_profile(me)
    hidden = classify.hidden_kinds(me)
    return ((lambda tags, category=None: classify.grade_of(tags, profile, hidden, category)),
            (lambda tags, category=None: classify.chips_of(tags, profile, category)))


MARK_LABELS = {"done": "신청함", "using": "쓰는 중"}


def others_marks(me_conn) -> dict[int, list[dict]]:
    """{item_id: [{name, state, label}]}: what the rest of the family marked (DESIGN 4 "가족")."""
    member = db_util.member_of(me_conn)
    if member is None:
        return {}
    return {item_id: [{**m, "label": f"{m['name']} {MARK_LABELS.get(m['state'], '')}".strip()} for m in rows]
            for item_id, rows in family_repo.others_marks(me_conn, member).items()}


def briefing_view(policy, me, briefing: dict) -> dict:
    """A daily briefing as tiers (how useful, arrange.TIERS) holding categories (what about),
    without the entries the user has already handled or that are left out (not settled, the
    application period over). Grades, tiers, categories and the left-out check are worked out
    again on every view, so hiding a kind or a passing deadline shows at once, without building
    the briefing again. Only daily briefings are shown: past briefings have no page (2026-12-08:
    nobody compares one day's list with another's)."""
    body = briefing.get("body") or {}
    today_d = config.today_local()
    today = today_d.isoformat()
    states = benefit_repo.get_item_states(me)
    marks = others_marks(me)
    grader = make_grader(me)
    urgent_until = (today_d + timedelta(days=config.settings().urgent_days)).isoformat()
    items: dict[Any, dict | None] = {}

    def item_of(item_id):
        if item_id not in items:
            items[item_id] = policy_repo.get_item(policy, item_id) if item_id else None
        return items[item_id]

    by_level: dict[str, list[dict]] = {}
    hidden = 0
    left_out = body.get("left_out") or 0  # left out when it was built
    summary = {"urgent": 0, "fresh": 0, "changed": 0}
    for section in body.get("sections") or []:
        sid = section.get("id")
        for entry in section.get("entries") or []:
            if benefit_repo.state_hides(states.get(entry.get("item_id")), today):
                hidden += 1
                continue
            item = item_of(entry.get("item_id"))
            if arrange.left_out_reason(item, today):
                left_out += 1
                continue
            entry = dict(entry)
            # Briefings built before 2026-12-08 have no flags or category: the section says it.
            entry.setdefault("fresh", sid == "new")
            entry.setdefault("changed", sid == "changed")
            entry["category"] = (arrange.category_of(item) if item is not None
                                 else entry.get("category") or arrange.OTHER_CATEGORY)
            entry["others"] = marks.get(entry.get("item_id"), [])
            if grader is not None:
                grade_of, chips_of = grader
                entry["grade"] = grade_of(entry.get("tags"), entry["category"])
                entry["chips"] = chips_of(entry.get("tags"), entry["category"])
            level = arrange.tier_of(entry.get("verdict"), entry.get("grade"))
            if level != "reference":
                due = entry.get("due")
                summary["urgent"] += bool(due and today <= due <= urgent_until)
                summary["fresh"] += bool(entry["fresh"])
                summary["changed"] += bool(entry["changed"])
            by_level.setdefault(level, []).append(entry)
    entry_order = brief.entry_order
    groups = []
    for level in arrange.TIERS:
        entries = by_level.get(level["id"]) or []
        if not entries:
            continue
        if entry_order is not None:
            entries.sort(key=entry_order)
        cats = arrange.group_by_category(entries, lambda e: e["category"])
        if entry_order is not None:
            # The category holding the most useful entry (grade, importance, due) comes first;
            # among equals the bigger one (the order group_by_category gave, kept by a stable sort).
            cats.sort(key=lambda c: entry_order(c["rows"][0])[:4])
        groups.append({**level, "count": len(entries),
                       "categories": [{"name": c["name"], "entries": c["rows"]} for c in cats]})
    return {"briefing": briefing, "groups": groups, "hidden": hidden,
            "left_out": left_out, "summary": summary,
            "open_questions": body.get("open_questions") or 0,
            "generated_at": body.get("generated_at")}


def wallet_cards(policy, me) -> list[dict]:
    """The benefits in use, flagged ones (ended, ending soon, no longer applicable) first."""
    today = config.today_local()
    today_s = today.isoformat()
    soon = (today + timedelta(days=config.settings().wallet_notice_days)).isoformat()
    cards = []
    for item_id, state in benefit_repo.get_item_states(me).items():
        if state["state"] != "using":
            continue
        item = policy_repo.get_item(policy, item_id)
        if item is None:
            continue
        match = benefit_repo.latest_match_for_item(me, item_id)
        until = state.get("until_day")
        card = {"item": item, "match": match, "use": (match or {}).get("tags") or {}, "until": until,
                "ended": bool(until and until < today_s),
                "ending": bool(until and today_s <= until <= soon),
                "not_applicable": bool(match and match["verdict"] == "비해당"),
                "item_ended": item["status"] == "종료"}
        card["flagged"] = any(card[k] for k in ("ended", "ending", "not_applicable", "item_ended"))
        cards.append(card)
    cards.sort(key=lambda c: (not c["flagged"], c["until"] or "9999-12-31", c["item"]["title"]))
    return cards


def related_benefits(policy, me, spec: dict) -> list[dict]:
    """Benefits judged 해당 or 불확실 (current version, not marked 관심 없음) whose title, other
    names or summary has one of the app's words (life.tools.appkit.project.terms): 해당 first, then the
    more important."""
    if not project.terms(spec):
        return []
    states = benefit_repo.get_item_states(me)
    seen: set[int] = set()
    out = []
    for match in sorted(benefit_repo.list_matches(me, verdicts=["해당", "불확실"]), key=lambda m: -m["id"]):
        item_id = match["item_id"]
        if item_id in seen:
            continue
        seen.add(item_id)
        item = policy_repo.get_item(policy, item_id)
        if item is None or item["status"] not in policy_repo.CURRENT_STATUSES \
                or match["item_version"] != item["current_version"]:
            continue
        state = states.get(item_id)
        if (state or {}).get("state") == "ignored":
            continue
        if project.relates(spec, item["title"], item.get("aliases") or [], item.get("summary") or ""):
            out.append({"item": item, "match": match, "state": state})
    out.sort(key=lambda r: (r["match"]["verdict"] != "해당", -(r["match"].get("importance") or 0),
                            r["item"]["title"]))
    return out


WALLET_FLAGGED = "먼저 볼 것"


def wallet_groups(cards: list[dict]) -> list[dict]:
    """Flagged cards (ended, ending soon, no longer applicable) first as one group, then the rest
    by category."""
    flagged = [c for c in cards if c["flagged"]]
    groups = [{"name": WALLET_FLAGGED, "rows": flagged}] if flagged else []
    return groups + arrange.group_by_category([c for c in cards if not c["flagged"]],
                                              lambda c: arrange.category_of(c["item"]))


def _is_current_version_match(match: dict, item: dict) -> bool:
    return match["item_version"] == item["current_version"]


def match_is_stale(me_conn, match: dict | None, item: dict) -> bool:
    """The verdict on the page no longer stands: the item, the profile or the calendar moved on."""
    if not match:
        return False
    if not _is_current_version_match(match, item):
        return True
    profile = profile_repo.get_profile(me_conn)
    if not profile:
        return False  # nothing is judged without a profile, so nothing is waiting either
    try:
        return not match_mod.is_valid(match, profile, config.today_local())
    except Exception as exc:  # noqa: BLE001
        log.debug("is_valid unavailable: %s", exc)
        return False


def item_view(policy, me, item: dict) -> dict:
    """What the item page draws: the item's amendments newest first, its quotes with the title of the
    document each came from, its sources and versions, the member's verdict with its grade, and what the
    member and the rest of the family marked."""
    item_id = item["id"]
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
    grader = make_grader(me)
    if grader is not None and tags:
        category = arrange.category_of(item)
        grade, chips = grader[0](tags, category), grader[1](tags, category)
        hidden_kinds = classify.hidden_kinds(me)
    return {"item": item, "body": body, "amendments": amendments, "evidence": evidence, "sources": sources,
            "versions": policy_repo.list_versions(policy, item_id), "match": match,
            "match_stale": match_is_stale(me, match, item), "use": tags,
            "grade": grade, "grade_chips": chips or [], "hidden_kinds": hidden_kinds,
            "kind_labels": classify.KIND_LABELS, "hideable_kinds": classify.HIDEABLE_KINDS,
            "state": benefit_repo.get_item_states(me).get(item_id),
            "others": others_marks(me).get(item_id, [])}


def question_cards(policy, me) -> list[dict]:
    """The open questions as the questions page draws them: the input of the profile field a question
    asks (none for a question in words, or about a derived field) and the title of the item it is for."""
    cards = []
    for q in benefit_repo.list_questions(me, status="open"):
        f = fields.FIELD_BY_KEY.get(q["field_key"]) if q["field_key"] else None
        if f is not None and f.derived:
            f = None
        item = policy_repo.get_item(policy, q["item_id"]) if q["item_id"] else None
        cards.append({"q": q, "field": profile_view.field_view(f, None) if f else None,
                      "item_title": item["title"] if item else None})
    return cards


def filtered_view(policy, me) -> dict:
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
    return {"groups": groups, "total": len(rows),
            "left_out": [{"reason": k, "rows": v} for k, v in left_out.items() if v]}


def latest_briefing(me) -> tuple[dict | None, str | None]:
    briefing = benefit_repo.get_briefing(me, day=config.today_local().isoformat())
    if briefing is not None:
        return briefing, None
    briefing = benefit_repo.get_briefing(me)
    note = f"오늘 혜택 브리핑은 아직 없어서 {fmt.kdate(briefing['day'])} 것을 보여드려요." if briefing else None
    return briefing, note


HOSTED = {"ask": "ask"}  # the assistant's pages that stand under this app's tabs: page -> the tab
SHELL = {"tab": "apps", "app_mode": True}  # how base.html stands around the app's pages


def frame_data(me, sys_tab: str | None, back: str | None = None) -> dict:
    """What the React frame (ui/sysapp.frame.tsx) reads: the app, the tab that is open, its numbers
    on top (an item page, `back`, has none)."""
    latest = benefit_repo.get_briefing(me)
    using = sum(1 for s in benefit_repo.get_item_states(me).values() if s["state"] == "using")
    return {"name": "sysapp", "app": {"key": APP.key, "name": APP.name, "icon": APP.icon, "color": APP.color},
            "tab": sys_tab, "back": back,
            "questions": len(benefit_repo.list_questions(me, status="open")),
            "counts": {"benefits": int((latest or {}).get("notify_count") or 0), "using": using}}


def frame(page: str, request: Request, me) -> dict | None:
    """APP.frame: the app's own frame around one of the assistant's pages (물어보기 is one of its
    tabs): {"frame": what the React frame reads, "shell": how base.html stands}."""
    if page not in HOSTED:
        return None
    return {"frame": frame_data(me, HOSTED[page]), "shell": SHELL}


# ---- the pages' data (ui/*.page.tsx draw it; the frame is ui/sysapp.frame.tsx) ----


def consts() -> dict:
    """The words the pages show for a code, sent with each page that shows them."""
    return {"use_badges": USE_BADGES, "use_labels": USE_LABELS, "domain_labels": DOMAIN_LABELS,
            "again_days": AGAIN_DAYS}


def head(item: dict) -> dict:
    """What a list shows of an item: its body and the rest stay on the server."""
    return {"id": item["id"], "title": item["title"], "status": item["status"], "summary": item.get("summary")}


def _wallet_row(card: dict) -> dict:
    use = card.get("use") or {}
    return {"item": head(card["item"]), "use": {k: use.get(k) for k in ("pattern", "how", "until_text")},
            **{k: card[k] for k in ("until", "ended", "ending", "not_applicable", "item_ended")}}


def benefits_page(policy, me) -> dict:
    """/benefits: the briefing as tiers and categories, the benefits in use on top."""
    briefing, note = latest_briefing(me)
    share = profile_view.share_of(me)
    view = None
    if briefing:
        view = briefing_view(policy, me, briefing)
        view["briefing"] = {"title": briefing.get("title"), "created_at": briefing.get("created_at")}
        for g in view["groups"]:
            for c in g["categories"]:
                c["entries"] = [{**e, "use_action": arrange.use_action(e.get("tags"))} for e in c["entries"]]
    return {"frame": frame_data(me, "home"), "note": note, "profile_empty": not profile_repo.get_profile(me),
            "share": share, "pending": pending_count(policy, me) if share["enough"] else 0, "view": view,
            "wallet": [_wallet_row(c) for c in wallet_cards(policy, me)], "consts": consts()}


def item_page(policy, me, item: dict) -> dict:
    """/items/{id}: everything item_view gives, the first button's words, and the frame with a way back."""
    view = item_view(policy, me, item)
    view["item"] = {k: v for k, v in item.items() if k != "body"}  # the body is sent once, as `body`
    view["versions"] = [{k: v.get(k) for k in ("version", "created_at", "change_summary")} for v in view["versions"]]
    return {**view, "act": arrange.use_action(view["use"]), "frame": frame_data(me, None, back=APP.url),
            "consts": consts()}


def wallet_page(policy, me) -> dict:
    cards = wallet_cards(policy, me)
    return {"frame": frame_data(me, "wallet"), "count": len(cards),
            "groups": [{"name": g["name"], "rows": [_wallet_row(c) for c in g["rows"]]} for g in wallet_groups(cards)],
            "notice_days": config.settings().wallet_notice_days, "consts": consts()}


def questions_page(policy, me) -> dict:
    share = profile_view.share_of(me)
    return {"frame": frame_data(me, "questions"), "cards": question_cards(policy, me), "share": share,
            "pending": pending_count(policy, me) if share["enough"] else 0}


def filtered_page(policy, me) -> dict:
    view = filtered_view(policy, me)
    return {"frame": frame_data(me, "filtered"), "total": view["total"],
            "groups": [{"name": g["name"], "more": g["more"],
                        "rows": [{"item": head(r["item"]), "match": {k: r["match"].get(k) for k in ("why", "created_at")}}
                                 for r in g["rows"]]} for g in view["groups"]],
            "left_out": [{"reason": g["reason"],
                          "rows": [{"item": head(r["item"]), "headline": r["match"].get("headline"), "period": r["period"]}
                                   for r in g["rows"]]} for g in view["left_out"]]}


def app_benefits_page(policy, me, app_row: dict) -> dict:
    spec = app_row["spec"]
    return {"app": {"id": app_row["id"], "name": app_row["name"], "icon": spec.get("icon")},
            "rows": [{"item": head(r["item"]), "verdict": r["match"]["verdict"], "headline": r["match"].get("headline"),
                      "state": (r["state"] or {}).get("state")} for r in related_benefits(policy, me, spec)],
            "words": project.terms(spec), "profile_empty": not profile_repo.get_profile(me)}


# ---- what the rest of life shows of 정부 혜택 (registered in routes.py) ----


def app_links(ctx, app_row: dict) -> list[dict]:
    """관련 혜택 in a built app's menu: how many benefits share the app's words."""
    return [{"label": "관련 혜택", "url": f"/apps/{app_row['id']}/benefits",
             "count": len(related_benefits(ctx.policy, ctx.me, app_row["spec"]))}]


def settings_runs(ctx, request) -> dict:
    """설정 > 최근 실행: the last runs of the daily job."""
    runs = runs_repo.list_runs(ctx.me, limit=10)
    for run in runs:
        run["status_label"] = RUN_STATUS_LABELS.get(run["status"], run["status"])
        run["job_label"] = JOB_LABELS.get(run["job"], run["job"])
        run["stats_text"] = json.dumps(run.get("stats") or {}, ensure_ascii=False, indent=2)
    return {"runs": runs, "running": runs_repo.has_running_run(ctx.me, "daily")}


def settings_kinds(ctx, request) -> dict:
    """설정 > 참고로만 보는 종류: the kinds the member folded away."""
    labels = classify.KIND_LABELS
    return {"hidden_kinds": [(k, labels.get(k, k)) for k in classify.hidden_kinds(ctx.me)]}
