"""The daily briefing, built without an LLM. docs/impl/32-apps-benefits-pipeline.md

There is no weekly list any more (2026-12-08): what was filtered out is on the 걸러낸 것 page,
grouped by category, at any time."""

from __future__ import annotations

import logging
from datetime import date, timedelta

from life.core import config
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.pipeline import arrange, classify
from life.apps.benefits.pipeline.lifecycle import upcoming_dues
from life.apps.benefits.pipeline.match import is_valid, todo_out_of_date

log = logging.getLogger("life.pipeline")

SECTIONS = (
    ("urgent", "기한이 가까운 것"),
    ("new", "새로 해당되는 것"),
    ("changed", "바뀐 것"),
    ("uncertain", "해당 여부가 불확실한 것"),
    ("ongoing", "계속 해당되는 것"),
    ("reference", "참고"),
)
_SHOWN_VERDICTS = ("해당", "불확실")
_SOON_DAYS = 3
_GRADE_RANK = {1: 0, None: 1, 2: 1, 3: 2}


def entry_order(entry: dict) -> tuple:
    """Grade 1 first, then no grade and 2, then 3; then importance, due date, title."""
    due = entry.get("due")
    return (_GRADE_RANK.get(entry.get("grade"), 1), entry.get("importance") or 2, due is None,
            due or "", entry.get("title") or "")


def _previous_entries(prev: dict | None) -> dict[int, tuple[str, dict]]:
    out: dict[int, tuple[str, dict]] = {}
    if prev:
        for section in prev["body"].get("sections", []):
            for entry in section.get("entries", []):
                out[entry["item_id"]] = (section["id"], entry)
    return out


def _days_until(due: str, day: date) -> int:
    return (date.fromisoformat(due) - day).days


def _earliest_due(todo: list[dict], day: str) -> str | None:
    dues = [t["due"] for t in todo if t.get("due") and t["due"] >= day]
    return min(dues) if dues else None


def wallet_ending(policy_conn, states: dict[int, dict], day: date) -> list[dict]:
    """Benefits in use whose last day is between today and wallet_notice_days ahead."""
    limit = (day + timedelta(days=config.settings().wallet_notice_days)).isoformat()
    out = []
    for item_id, state in states.items():
        until = state.get("until_day")
        if state["state"] != "using" or not until or not day.isoformat() <= until <= limit:
            continue
        item = policy_repo.get_item(policy_conn, item_id)
        if item is not None:
            out.append({"item_id": item_id, "title": item["title"], "until": until})
    out.sort(key=lambda e: (e["until"], e["title"]))
    return out


def build_briefing(policy_conn, me_conn, *, day: date | None = None) -> dict:
    day = day or config.today_local()
    day_s = day.isoformat()
    profile = profile_repo.get_profile(me_conn)
    states = benefit_repo.get_item_states(me_conn)
    prev = benefit_repo.previous_briefing(me_conn, before_day=day_s)
    prev_entries = _previous_entries(prev)
    urgent_days = config.settings().urgent_days
    hidden = classify.hidden_kinds(me_conn)

    sections: dict[str, list[dict]] = {sid: [] for sid, _ in SECTIONS}
    notify = 0
    left_out = 0
    for item in policy_repo.list_items(policy_conn):
        if benefit_repo.state_hides(states.get(item["id"]), day_s):
            continue
        match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
        stale = False
        if match is None:
            match = benefit_repo.latest_match_for_item(me_conn, item["id"])
            stale = True
        if match is None or match["verdict"] not in _SHOWN_VERDICTS:
            continue
        if arrange.left_out_reason(item, day_s):
            left_out += 1  # not settled yet, or its application period is over: nothing to act on
            continue
        outdated = todo_out_of_date(match, day_s)
        if not stale and not is_valid(match, profile, day):
            stale = True

        todo = [{"text": t.get("text"), "due": t.get("due"), "documents": t.get("documents") or [],
                 "unverified": bool(t.get("unverified"))} for t in match["todo"]]
        # A step whose date has passed is no longer something to do. It stays only when it is
        # all the verdict has.
        ahead = [t for t in todo if not t["due"] or t["due"] >= day_s]
        if ahead:
            todo = ahead
        due = _earliest_due(todo, day_s)
        if due is None and outdated:
            # The verdict speaks of a date that has gone by and has not been written again yet
            # (no calls left today): the item's own next date is the best there is.
            later = upcoming_dues(item["body"], day_s)
            due = later[0] if later else None
        prev_section, prev_entry = prev_entries.get(item["id"], (None, None))
        tags = match.get("tags")
        grade = classify.grade_of(tags, profile, hidden, arrange.category_of(item))
        counts = grade in (1, None)  # only grade 1 (or not graded yet) is pushed
        fresh = prev_entry is None
        changed = not fresh and (prev_entry.get("item_version") or 0) < item["current_version"]
        change_summary = None
        if changed:
            for version in policy_repo.list_versions(policy_conn, item["id"]):
                if version["version"] == item["current_version"]:
                    change_summary = version["change_summary"]
                    break
        if grade == 3:
            section = "reference"
        elif due is not None and _days_until(due, day) <= urgent_days:
            section = "urgent"
            if counts and (_days_until(due, day) <= _SOON_DAYS or prev_section != "urgent"):
                notify += 1
        elif changed:
            section = "changed"
            notify += counts
        elif fresh:
            section = "new"
            notify += counts
        elif match["verdict"] == "불확실":
            section = "uncertain"
        else:
            section = "ongoing"

        sections[section].append({
            "item_id": item["id"], "item_key": item["key"], "title": item["title"],
            "headline": match["headline"] or item["title"], "why": match["why"],
            "verdict": match["verdict"], "status": item["status"], "confirmed": item["confirmed"],
            "importance": match["importance"], "due": due, "unverified": match["unverified"],
            "todo": todo, "change_summary": change_summary, "basis_note": item["basis_note"],
            "stale": stale, "item_version": item["current_version"], "tags": tags, "grade": grade,
            "fresh": fresh, "changed": changed, "category": arrange.category_of(item),
        })

    for entries in sections.values():
        entries.sort(key=entry_order)

    open_questions = benefit_repo.list_questions(me_conn, status="open")
    since = prev["created_at"] if prev else None
    notify += sum(1 for q in open_questions if since is None or q["created_at"] > since)

    ending = wallet_ending(policy_conn, states, day)
    told = {e.get("item_id") for e in ((prev or {}).get("body") or {}).get("wallet", {}).get("ending", [])}
    notify += sum(1 for e in ending if e["item_id"] not in told)

    entry_count = sum(len(v) for v in sections.values())
    body = {
        "day": day_s, "generated_at": config.now_iso(), "notify_count": notify,
        "open_questions": len(open_questions), "left_out": left_out,
        "sections": [{"id": sid, "title": title, "entries": sections[sid]} for sid, title in SECTIONS],
        "wallet": {"using": sum(1 for s in states.values() if s["state"] == "using"), "ending": ending},
    }
    title = f"{day.month}월 {day.day}일 브리핑"
    briefing_id = benefit_repo.save_briefing(me_conn, day=day_s, kind="daily", title=title, body=body,
                                        entry_count=entry_count, notify_count=notify)
    return {"id": briefing_id, "day": day_s, "title": title, "body": body,
            "entry_count": entry_count, "notify_count": notify}
