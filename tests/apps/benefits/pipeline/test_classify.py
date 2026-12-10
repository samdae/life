"""Grade facts and use pattern (pipeline/classify.py) and how the briefing uses them."""

from __future__ import annotations

from datetime import date

import pytest

from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget, LLMQuotaError
from life.apps.benefits.pipeline import classify
from life.apps.benefits.pipeline.brief import build_briefing
from life.apps.benefits.pipeline.match import match_all

D1 = date(2026, 12, 3)

pytestmark = pytest.mark.usefixtures("classify_on")  # the pass itself is what is tested here


def tags(**over) -> dict:
    t = {"pattern": "once", "how": "", "until": None, "until_text": "", "basis": "anyone",
         "money": False, "health": "none", "kind": "support", "interest": False}
    t.update(over)
    return t


def result(key, **over) -> dict:
    r = {"item_key": key, **tags(**over)}
    return r


# --- grade rules (pure code) ---------------------------------------------------------------------


@pytest.mark.parametrize("t, grade", [
    (tags(basis="mine", money=True), 1),
    (tags(basis="mine", health="benefit"), 1),
    (tags(basis="mine", interest=True), 1),
    (tags(basis="mine"), 2),
    (tags(money=True), 2),
    (tags(health="benefit"), 2),
    (tags(health="desk"), 3),
    (tags(kind="program"), 3),
    (None, None),
])
def test_grade_rules(t, grade):
    assert classify.grade_of(t, {}) == grade


def test_jobs_drop_to_grade_3_only_when_the_person_is_not_looking_for_work():
    job = tags(basis="mine", money=True, kind="job")
    assert classify.grade_of(job, {}) == 1  # how they work is unknown: not lowered
    assert classify.grade_of(job, {"employment_types": ["프리랜서(3.3% 원천징수)"]}) == 3
    assert classify.grade_of(job, {"employment_types": ["무직·구직 중"]}) == 1
    assert classify.grade_of(job, {"employment_types": ["정규직 근로자"], "planned_events": ["이직·퇴사"]}) == 1


def test_hidden_kinds_are_grade_3_and_stored_in_kv(me_conn):
    assert classify.hidden_kinds(me_conn) == []
    assert classify.set_kind_hidden(me_conn, "program", True) == ["program"]
    assert classify.set_kind_hidden(me_conn, "job", True) == ["job", "program"]
    assert classify.grade_of(tags(basis="mine", money=True, kind="program"), {}, classify.hidden_kinds(me_conn)) == 3
    assert classify.set_kind_hidden(me_conn, "program", False) == ["job"]
    with pytest.raises(ValueError):
        classify.set_kind_hidden(me_conn, "support", True)


def test_chips_and_until():
    assert classify.chips_of(tags(basis="mine", money=True, health="benefit", interest=True)) == [
        "내 조건", "돈", "건강", "관심사"]
    assert classify.chips_of(tags(health="desk")) == []
    assert classify.normalize_until("2027-03") == "2027-03-31"
    assert classify.normalize_until("2028-02-30") is None
    assert classify.normalize_until("내년") is None


def test_picked_focus_areas_make_their_categories_of_interest():
    from life.core.profile import fields
    assert set(classify.FOCUS_CATEGORIES) == set(fields.FOCUS_AREAS) - {"노후·연금", "없음"}
    profile = {"focus_areas": ["육아·보육", "세금·절세"]}
    plain = tags(basis="mine")
    assert classify.grade_of(plain, profile, category="보육·교육") == 1
    assert classify.grade_of(plain, profile, category="세금") == 1
    assert classify.grade_of(plain, profile, category="보건·의료") == 2
    assert classify.grade_of(plain, {}, category="보육·교육") == 2
    assert classify.grade_of(tags(), profile, category="보육·교육") == 2  # interest alone
    assert classify.chips_of(plain, profile, "보육·교육") == ["내 조건", "관심사"]
    assert classify.chips_of(plain, profile) == ["내 조건"]
    text = classify.interests_text({"focus_areas": ["건강·의료", "없음"], "focus_note": "러닝"})
    assert text == "- 관심 분야: 건강·의료" + chr(10) + "- 그 밖의 관심사: 러닝"
    assert classify.interests_text({"focus_areas": ["없음"]}) == "없음"


def test_focus_areas_are_no_condition_of_a_benefit():
    from life.apps.benefits.pipeline.triage import profile_lines
    lines = profile_lines({"birth_year": 1990, "focus_areas": ["건강·의료"], "focus_note": "러닝"}, D1)
    assert "focus" not in lines and "birth_year" in lines


# --- the fast-model pass -------------------------------------------------------------------------


@pytest.fixture
def shown(policy_conn, me_conn, put_item, extracted):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990, "focus_note": "육아"})
    items = []
    for n, title in enumerate(("임산부 주차", "산불진화대 모집", "월세 공제", "안 맞는 것")):
        item = put_item(extracted(title=title, summary=title), url=f"https://x/{n}")
        verdict = "비해당" if title == "안 맞는 것" else "해당"
        benefit_repo.save_match(me_conn, item_id=item["id"], item_version=1, profile_hash="h",
                           verdict=verdict, stage="llm", why="이유", deps={}, headline=title)
        items.append(item)
    return items


def test_classify_tags_shown_verdicts_and_ignores_bad_rows(policy_conn, me_conn, shown):
    parking, job, rent, _ = shown
    fp = FakeProvider({"classify": {"results": [
        result(parking["key"], pattern="repeat", how="주차할 때 표지를 붙여요", until="2027-09",
               basis="mine", money=True),
        result(job["key"], kind="job", basis="mine", money=True),
        result("없는 키", pattern="once"),
    ]}})
    n = classify.classify_shown(policy_conn, me_conn, fp, budget=Budget(5), as_of=D1)
    assert n == 2
    call = fp.calls[0]
    assert call["tier"] == "normal"
    assert "육아" in call["prompt"]  # the interests are given
    assert "안 맞는 것" not in call["prompt"]  # only shown verdicts are sent
    saved = benefit_repo.get_match(me_conn, parking["id"], 1)["tags"]
    assert saved["pattern"] == "repeat" and saved["until"] == "2027-09-30" and saved["money"] is True
    assert benefit_repo.get_match(me_conn, rent["id"], 1)["tags"] is None  # left out: tried again later
    # a second pass sends only what still has no tags
    fp2 = FakeProvider({"classify": {"results": [result(rent["key"], money=True)]}})
    assert classify.classify_shown(policy_conn, me_conn, fp2, budget=Budget(5), as_of=D1) == 1
    assert rent["title"] in fp2.calls[0]["prompt"] and "임산부 주차" not in fp2.calls[0]["prompt"]


def test_a_new_verdict_clears_the_tags(policy_conn, me_conn, shown):
    parking = shown[0]
    fp = FakeProvider({"classify": {"results": [result(parking["key"])]}})
    classify.classify_shown(policy_conn, me_conn, fp, budget=Budget(5), as_of=D1)
    assert benefit_repo.get_match(me_conn, parking["id"], 1)["tags"] is not None
    benefit_repo.save_match(me_conn, item_id=parking["id"], item_version=1, profile_hash="h",
                       verdict="해당", stage="llm", why="다시", deps={})
    assert benefit_repo.get_match(me_conn, parking["id"], 1)["tags"] is None


def test_quota_stops_the_pass(policy_conn, me_conn, shown):
    stats = {"stopped": None}
    fp = FakeProvider({"classify": LLMQuotaError("한도")})
    assert classify.classify_shown(policy_conn, me_conn, fp, budget=Budget(5), as_of=D1, stats=stats) == 0
    assert stats["stopped"] == "quota"


def test_match_all_runs_the_pass_after_judging(policy_conn, me_conn, shown, classify_on):
    fp = FakeProvider({"classify": {"results": [result(i["key"]) for i in shown]}})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=D1)
    assert r["classified"] == 3
    assert [c["task"] for c in fp.calls] == ["classify"]


# --- briefing ----------------------------------------------------------------------------------


def test_briefing_puts_grade_3_in_reference_and_pushes_grade_1_only(policy_conn, me_conn, shown):
    parking, job, rent, _ = shown
    profile_repo.set_profile_values(me_conn, {"employment_types": ["프리랜서(3.3% 원천징수)"]})
    for item, t in ((parking, tags(basis="mine", money=True, pattern="repeat", how="표지를 붙여요")),
                    (job, tags(basis="mine", money=True, kind="job")),
                    (rent, tags(money=True))):
        benefit_repo.set_match_tags(me_conn, benefit_repo.get_match(me_conn, item["id"], 1)["id"], t)
    r = build_briefing(policy_conn, me_conn, day=D1)
    by_section = {s["id"]: [e["title"] for e in s["entries"]] for s in r["body"]["sections"]}
    assert by_section["new"] == ["임산부 주차", "월세 공제"]  # grade 1 first
    assert by_section["reference"] == ["산불진화대 모집"]
    assert r["notify_count"] == 1  # only the grade 1 entry
    entry = [e for s in r["body"]["sections"] for e in s["entries"] if e["title"] == "임산부 주차"][0]
    assert entry["grade"] == 1 and entry["tags"]["how"] == "표지를 붙여요"
