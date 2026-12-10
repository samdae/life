"""The fast first pass over catalog items, and judge batches packed by size."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest

from life.apps.benefits.collect import gov24
from life.apps.benefits.collect.sources import seed_sources
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget, LLMOutputError
from life.apps.benefits.pipeline import triage as triage_mod
from life.apps.benefits.pipeline.match import match_all

AS_OF = date(2026, 12, 7)
PROFILE = {"birth_year": 1990, "gender": "남성", "marital_status": "기혼", "children_birth_years": [2022],
           "employment_types": ["정규직 근로자"], "region_sido": "경기도", "region_sigungu": "고양시",
           "houses_owned": 0, "household_size": 3, "dependent_parents_count": 0, "special_status": ["없음"],
           "income_band": "76~100%", "disabled_self": False, "disabled_family": False,
           "expecting_child": False, "spouse_birth_year": 1992, "spouse_has_income": True,
           "planned_events": ["없음"]}


def svc(sid, title, views, **over):
    row = {"서비스ID": sid, "서비스명": title, "소관기관명": "보건복지부", "소관기관유형": "중앙행정기관",
           "소관기관코드": "1352000", "사용자구분": "개인", "조회수": str(views), "수정일시": "20261101",
           "서비스목적요약": f"{title} 목적", "지원대상": "○ " + "대상 설명 " * 40, "지원내용": "○ 현금 지원 " * 30,
           "신청방법": "온라인신청", "신청기한": "상시신청"}
    row.update(over)
    return row


@pytest.fixture
def items(policy_conn, me_conn):
    seed_sources(policy_conn)
    gov = next(s for s in policy_repo.list_sources(policy_conn) if s["key"] == "gov24.services")
    services = [svc("A1", "아동수당", 50), svc("F1", "어업인 안전보험", 900), svc("P1", "부모급여", 300)]
    policy_repo.sync_catalog_entries(policy_conn, gov["id"], gov24.to_rows(services, []))
    profile_repo.set_profile_values(me_conn, PROFILE)


def keys_in(prompt):
    return re.findall(r'"key": "([^"]+)"', prompt)


def triage_drop(*titles_to_drop):
    def fn(prompt, files):
        items = json.loads(prompt.split("<자료>\n", 1)[1].split("\n</자료>", 1)[0])
        return {"results": [{"item_key": i["key"], "keep": i["title"] not in titles_to_drop,
                             "why": "어업인 아님" if i["title"] in titles_to_drop else "자녀 있음",
                             "used_fields": ["employment_types"]} for i in items]}
    return fn


def judge_ok(prompt, files):
    keys = re.findall(r"^- (\S+): sources/\d+\.txt$", prompt, flags=re.M)
    return {"results": [{"item_key": k, "verdict": "해당", "headline": "신청하기", "why": "자녀",
                         "importance": 2, "used_fields": [], "todo": [], "missing": [], "quotes": []} for k in keys]}


def test_triage_drops_what_plainly_does_not_apply_and_judges_the_rest(policy_conn, me_conn, items):
    fp = FakeProvider({"triage": triage_drop("어업인 안전보험"), "judge": judge_ok})
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(10), as_of=AS_OF)
    assert stats["triaged"] == 3 and stats["triaged_out"] == 1 and stats["judged"] == 2
    triage_call, judge_call = fp.calls
    assert triage_call["tier"] == "normal" and judge_call["tier"] == "high"
    # most viewed first; only short text goes to the fast model
    titles = [i["title"] for i in json.loads(triage_call["prompt"].split("<자료>\n")[1].split("\n</자료>")[0])]
    assert titles == ["어업인 안전보험", "부모급여", "아동수당"]
    assert "현금 지원 현금 지원" not in triage_call["prompt"] and "- birth_year: 1990" in triage_call["prompt"]
    by_title = {i["title"]: i for i in policy_repo.list_items(policy_conn)}
    dropped = benefit_repo.get_match(me_conn, by_title["어업인 안전보험"]["id"], 1)
    assert dropped["verdict"] == "비해당" and dropped["stage"] == "triage" and dropped["importance"] == 3
    assert dropped["why"] == "간단 검토: 어업인 아님" and "employment_types" in dropped["deps"]
    # judged most viewed first too
    assert re.findall(r"^- (\S+): sources", judge_call["prompt"], flags=re.M) == [
        by_title["부모급여"]["key"], by_title["아동수당"]["key"]]

    again = FakeProvider()
    stats = match_all(policy_conn, me_conn, again, budget=Budget(10), as_of=AS_OF)
    assert again.calls == [] and stats["kept"] == 3


def test_a_kept_item_waits_for_the_judge_without_a_second_triage(policy_conn, me_conn, items):
    fp = FakeProvider({"triage": triage_drop(), "judge": LLMOutputError("bad")})
    match_all(policy_conn, me_conn, fp, budget=Budget(10), as_of=AS_OF)
    fp2 = FakeProvider({"judge": judge_ok})
    stats = match_all(policy_conn, me_conn, fp2, budget=Budget(10), as_of=AS_OF)
    assert [c["task"] for c in fp2.calls] == ["judge"] and stats["judged"] == 3


def test_a_profile_change_in_a_used_field_triages_again(policy_conn, me_conn, items):
    match_all(policy_conn, me_conn, FakeProvider({"triage": triage_drop("어업인 안전보험"), "judge": judge_ok}),
              budget=Budget(10), as_of=AS_OF)
    profile_repo.set_profile_values(me_conn, {"employment_types": ["개인사업자"]})
    fp = FakeProvider({"triage": triage_drop(), "judge": judge_ok})
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(10), as_of=AS_OF)
    # only the dropped one rested on employment_types; the two judged ones still stand
    assert stats["kept"] == 2 and stats["triaged"] == 1 and stats["triaged_out"] == 0 and stats["judged"] == 1


def test_force_triages_again(policy_conn, me_conn, items):
    match_all(policy_conn, me_conn, FakeProvider({"triage": triage_drop("어업인 안전보험"), "judge": judge_ok}),
              budget=Budget(10), as_of=AS_OF)
    fp = FakeProvider({"triage": triage_drop(), "judge": judge_ok})
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(10), as_of=AS_OF, force=True)
    assert stats["triaged"] == 3 and stats["triaged_out"] == 0 and stats["judged"] == 3
    item = next(i for i in policy_repo.list_items(policy_conn) if i["title"] == "어업인 안전보험")
    assert benefit_repo.get_match(me_conn, item["id"], 1)["stage"] == "llm"


def test_triage_stops_on_the_budget(policy_conn, me_conn, items, monkeypatch):
    monkeypatch.setenv("LIFE_TRIAGE_BATCH", "2")
    fp = FakeProvider({"triage": triage_drop(), "judge": judge_ok})
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(1), as_of=AS_OF)
    assert stats["stopped"] == "budget" and stats["triaged"] == 2 and stats["judged"] == 0
    assert [c["task"] for c in fp.calls] == ["triage"]


def test_judge_batches_are_packed_by_size(policy_conn, me_conn, items, monkeypatch):
    monkeypatch.setenv("LIFE_JUDGE_BATCH_CHARS", "900")  # about one service text per call
    fp = FakeProvider({"triage": triage_drop(), "judge": judge_ok})
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(10), as_of=AS_OF)
    assert stats["judged"] == 3
    assert [c["task"] for c in fp.calls] == ["triage", "judge", "judge", "judge"]


def test_brief_of_keeps_it_short(policy_conn, me_conn, items):
    from life.apps.benefits.pipeline import catalog

    catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    item = next(i for i in policy_repo.list_items(policy_conn) if i["title"] == "아동수당")
    brief = triage_mod.brief_of(item)
    assert set(brief) == {"key", "title", "agency", "summary", "for"}
    assert len(brief["for"]) <= triage_mod.AUDIENCE_CHARS and brief["for"].endswith("…")
    assert "○" not in brief["for"]
