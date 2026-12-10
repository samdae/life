"""정부24 catalog: screen services by their condition codes and turn the ones that may apply into
items. No LLM.

The screen is lenient on purpose: it rules a service out only when the profile shows for certain
that nobody in the household fits a code the service is marked with. What it cannot tell (a
student in the family, a newly moved household) it lets through, and the cheap triage and the
judge decide later. When a service hangs on a profile value that is still unknown, the service
waits, and the values that many services wait on are asked first ("decisive questions").

This module runs the whole catalog and asks those questions. The parts: catalog_facts.py (what a service
says about who it is for), catalog_household.py (the household as the codes see it), catalog_screen.py
(the screen of one service), catalog_items.py (a service as an item).

docs/impl/32-apps-benefits-pipeline.md
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date

from life.apps.benefits.pipeline import catalog_facts, catalog_items, catalog_screen
from life.apps.benefits.pipeline.catalog_household import Household
from life.apps.benefits.pipeline.catalog_screen import Screen
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core import config
from life.core.profile import repo as profile_repo
from life.core.profile.eval import snapshot_deps

log = logging.getLogger("life.pipeline")

ENDED_REASON = "정부24 서비스 목록에서 빠졌습니다."


# --- decisive questions ----------------------------------------------------------------------

QUESTION_TEXT = {
    "region_sido": "어느 시·도에 사나요? (예: 경기도)",
    "region_sigungu": "어느 시·군·구에 사나요? (예: 고양시 일산동구)",
    "birth_year": "태어난 해가 언제인가요?",
    "gender": "성별을 알려 주세요.",
    "marital_status": "혼인 상태를 알려 주세요.",
    "household_size": "본인을 포함해 가구원이 몇 명인가요?",
    "spouse_birth_year": "배우자는 몇 년생인가요?",
    "children_birth_years": "자녀가 있나요? 있다면 출생연도를 알려 주세요.",
    "dependent_parents_count": "부양하는 부모·조부모가 몇 분인가요? (없으면 0)",
    "income_band": "가구 소득이 기준 중위소득의 어느 구간인가요? 모르면 건너뛰어도 돼요.",
    "special_status": "가구에 해당하는 것이 있나요? (농어업인, 국가보훈대상자, 다문화가족, 한부모가정 등)",
    "expecting_child": "임신 중이거나 출산 예정인가요?",
    "employment_types": "지금 어떤 형태로 일하고 있나요?",
    "spouse_has_income": "배우자에게 소득이 있나요?",
    "disabled_self": "장애인으로 등록되어 있나요?",
    "disabled_family": "부양가족 중 장애인이 있나요?",
    "houses_owned": "세대가 가진 주택이 몇 채인가요? (없으면 0)",
}
QUESTION_WHY = "정부24 혜택 {n:,}건이 이 답에 따라 갈려요"


def _declined(me_conn) -> set[str]:
    return {q["field_key"] for q in benefit_repo.list_questions(me_conn, status="dismissed") if q["field_key"]}


def _ask(me_conn, blocking: Counter, profile: dict, declined: set[str]) -> tuple[set[str], int]:
    """Open questions for the values the most services wait on. Returns (fields being asked,
    questions opened now)."""
    min_count = config.settings().catalog_question_min
    wanted = {k: n for k, n in blocking.items()
              if n >= min_count and k in QUESTION_TEXT and k not in profile and k not in declined}
    open_now = benefit_repo.list_questions(me_conn, status="open")
    for q in open_now:  # an item-less question nothing waits on any more is taken back
        if q["item_id"] is None and q["field_key"] and q["field_key"] not in wanted:
            benefit_repo.delete_question(me_conn, q["id"])
    open_now = benefit_repo.list_questions(me_conn, status="open")
    asked = {q["field_key"] for q in open_now if q["field_key"]}
    room = config.settings().max_open_questions - len(open_now)
    opened = 0
    for key, n in sorted(wanted.items(), key=lambda p: (-p[1], p[0])):
        if key in asked:
            continue  # already waiting for an answer
        if opened >= room:
            break
        if benefit_repo.open_question(me_conn, text=QUESTION_TEXT[key], field_key=key,
                                 why=QUESTION_WHY.format(n=n)) is not None:
            opened += 1
    return set(wanted), opened


# --- the whole catalog -----------------------------------------------------------------------


def refresh(policy_conn, me_conn, *, as_of: date | None = None) -> dict:
    """Screen every service for the current profile, keep the items of those that may apply up
    to date, end the items of services that left the catalog, and ask what many services wait on.
    """
    as_of = as_of or config.today_local()
    stats = {"entries": 0, "pass": 0, "fail": 0, "unknown": 0, "waiting": 0, "skip": 0,
             "new_items": 0, "updated_items": 0, "ended_items": 0, "questions": 0}
    for entry in policy_repo.gone_catalog_entries_with_items(policy_conn):
        item = policy_repo.get_item(policy_conn, entry["item_id"])
        if item is not None and item["status"] != "종료":
            policy_repo.end_item(policy_conn, item["id"], ended_at=as_of.isoformat(), reason=ENDED_REASON)
            stats["ended_items"] += 1
    profile = profile_repo.get_profile(me_conn)
    entries = policy_repo.list_catalog_entries(policy_conn)
    stats["entries"] = len(entries)
    if not entries:
        return stats
    regions = catalog_facts.region_map(entries)
    house = Household(profile, as_of)
    declined = _declined(me_conn)

    screened: list[tuple[dict, dict, Screen]] = []
    blocking: Counter = Counter()
    for entry in entries:
        f = catalog_facts.facts(entry, regions)
        s = catalog_screen.screen(f, profile, as_of, house=house)
        if s.result == "unknown":
            s.missing = [m for m in s.missing if m not in declined]
            if not s.missing:
                s = Screen("pass")
            else:
                blocking.update(s.missing)
        screened.append((entry, f, s))
    asked, stats["questions"] = _ask(me_conn, blocking, profile, declined)

    for entry, f, s in screened:
        result = s.result
        if result == "unknown" and not set(s.missing) & asked:
            result = "pass"  # waits on nothing worth a question: the triage looks at it
        stats["waiting" if result == "unknown" else result] += 1
        # An existing item is kept current even when it does not apply now: the match step
        # marks it not applicable from the same facts, and a change of profile may bring it back.
        if result == "pass" or entry.get("item_id"):
            outcome = catalog_items.materialize(policy_conn, entry, f)
            if outcome == "new":
                stats["new_items"] += 1
            elif outcome == "updated":
                stats["updated_items"] += 1
    log.info("catalog: %s", stats)
    return stats


def prefilter(item: dict, profile: dict, as_of: date, *,
              house: Household | None = None) -> tuple[str, dict] | None:
    """(why, deps) when the facts of a catalog item rule it out for this profile."""
    f = ((item.get("body") or {}).get("catalog") or {}).get("facts")
    if not f:
        return None
    s = catalog_screen.screen(f, profile, as_of, house=house)
    if s.result != "fail":
        return None
    return " / ".join(s.reasons), snapshot_deps(s.deps, profile, as_of=as_of)


def blocking_report(policy_conn, me_conn, *, as_of: date | None = None) -> dict:
    """Counts only, for the status command: how the catalog screens for the current profile."""
    as_of = as_of or config.today_local()
    profile = profile_repo.get_profile(me_conn)
    entries = policy_repo.list_catalog_entries(policy_conn)
    regions = catalog_facts.region_map(entries)
    house = Household(profile, as_of)
    results: Counter = Counter()
    blocking: Counter = Counter()
    for entry in entries:
        s = catalog_screen.screen(catalog_facts.facts(entry, regions), profile, as_of, house=house)
        results[s.result] += 1
        blocking.update(s.missing)
    return {"results": dict(results), "blocking": dict(blocking.most_common())}
