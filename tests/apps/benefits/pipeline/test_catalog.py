"""The 정부24 catalog (no LLM): a service's facts and region (catalog_facts), the screen (catalog_screen),
and the whole catalog as items and questions (catalog)."""

from __future__ import annotations

import re
from datetime import date

import pytest

from life.core import config
from life.apps.benefits.collect import gov24
from life.apps.benefits.collect.sources import seed_sources
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget
from life.apps.benefits.pipeline import catalog, catalog_facts, catalog_screen
from life.apps.benefits.pipeline.match import match_all

AS_OF = date(2026, 12, 7)

OWNER = {  # 36, married, one child born 2022, employee, renting, 고양시 일산동구
    "birth_year": 1990, "gender": "남성", "marital_status": "기혼", "spouse_birth_year": 1992,
    "spouse_has_income": True, "children_birth_years": [2022], "household_size": 3,
    "dependent_parents_count": 0, "employment_types": ["정규직 근로자"], "houses_owned": 0,
    "region_sido": "경기도", "region_sigungu": "고양시 일산동구", "disabled_self": False,
    "disabled_family": False, "expecting_child": False, "special_status": ["없음"],
    "planned_events": ["없음"], "income_band": "76~100%",
}


def svc(sid, title, *, agency="보건복지부", kind="중앙행정기관", code="1352000", users="개인", **over):
    row = {"서비스ID": sid, "서비스명": title, "소관기관명": agency, "소관기관유형": kind, "소관기관코드": code,
           "사용자구분": users, "조회수": "100", "수정일시": "20261101120000",
           "서비스목적요약": f"{title} 지원", "지원대상": "○ 대상자", "선정기준": "○ 소득 기준 이하인 가구",
           "지원내용": "○ 매월 현금 10만원 지급", "신청방법": "방문신청 또는 온라인신청",
           "신청기한": "상시신청", "접수기관": "주민센터"}
    row.update(over)
    return row


def cond(sid, **codes):
    return {"서비스ID": sid, **codes}


def entry_of(service, condition=None, regions=None):
    [row] = gov24.to_rows([service], [condition or cond(service["서비스ID"])])
    return catalog_facts.facts(row, regions or {})


def check(service, condition=None, profile=OWNER, regions=None):
    return catalog_screen.screen(entry_of(service, condition, regions), profile, AS_OF)


# --- regions -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name,key", [("경기도", "경기"), ("경기", "경기"), ("강원도", "강원"),
                                      ("강원특별자치도교육청", "강원"), ("전라북도", "전북"), ("서울특별시 광진구", "서울"),
                                      ("서울시", "서울"), ("고양시", None), ("", None)])
def test_sido_key_reads_old_and_new_names(name, key):
    assert catalog_facts.sido_key(name) == key


def test_local_corporations_take_the_region_of_their_government():
    rows = gov24.to_rows([svc("G1", "고양시 사업", agency="경기도 고양시", kind="시군구", code="3780000"),
                          svc("C1", "공사 사업", agency="고양도시개발공사", kind="지방공기업", code="3780000")], [])
    regions = catalog_facts.region_map(rows)
    assert regions["3780000"] == ("경기", "고양시")
    f = catalog_facts.facts(rows[1], regions)
    assert (f["local"], f["sido"], f["sigungu"], f["region_known"]) == (True, "경기", "고양시", True)


def test_region_screen():
    goyang = svc("G1", "고양 혜택", agency="경기도 고양시", kind="시군구")
    assert check(goyang).result == "pass"  # "고양시 일산동구" lives in 고양시
    assert check(svc("G2", "수원 혜택", agency="경기도 수원시", kind="시군구")).result == "fail"
    seoul = check(svc("G3", "서울 혜택", agency="서울특별시", kind="광역시도"))
    assert seoul.result == "fail" and seoul.deps == ["region_sido"] and "서울특별시" in seoul.reasons[0]
    assert check(svc("G4", "경기 혜택", agency="경기도", kind="광역시도")).result == "pass"
    assert check(svc("G5", "교육청", agency="경기도교육청", kind="교육청")).result == "pass"
    no_city = {k: v for k, v in OWNER.items() if k != "region_sigungu"}
    assert check(goyang, profile=no_city).missing == ["region_sigungu"]
    nowhere = {k: v for k, v in OWNER.items() if not k.startswith("region")}
    assert check(goyang, profile=nowhere).missing == ["region_sido"]
    assert check(svc("N1", "전국 혜택"), profile=nowhere).result == "pass"
    unknown = check(svc("C9", "어딘가 공사", agency="어느공사", kind="지방공기업", code="999"))
    assert unknown.result == "skip"


# --- people ------------------------------------------------------------------------------------


def test_age_is_checked_against_everyone_in_the_household():
    child = svc("K1", "아동 혜택")
    assert check(child, cond("K1", JA0110=0, JA0111=7)).result == "pass"           # the child is 4
    old = check(svc("O1", "어르신 혜택"), cond("O1", JA0110=65, JA0111=0))
    assert old.result == "fail" and "65세 이상" in old.reasons[0] and "age" in old.deps
    with_parents = {**OWNER, "dependent_parents_count": 1}
    assert check(svc("O1", "어르신 혜택"), cond("O1", JA0110=65, JA0111=0), with_parents).result == "pass"
    no_kids = {k: v for k, v in OWNER.items() if k != "children_birth_years"}
    assert check(child, cond("K1", JA0110=0, JA0111=7), no_kids).missing == ["children_birth_years"]
    assert check(child, cond("K1", JA0110=0, JA0111=0)).result == "pass"           # no limit at all


def test_gender_limits_only_a_one_person_household():
    women = cond("W1", JA0102="Y")
    assert check(svc("W1", "여성 혜택"), women).result == "pass"                     # the spouse may be
    alone = {**OWNER, "marital_status": "미혼", "household_size": 1, "children_birth_years": []}
    assert check(svc("W1", "여성 혜택"), women, alone).result == "fail"
    assert check(svc("W1", "여성 혜택"), cond("W1", JA0101="Y", JA0102="Y"), alone).result == "pass"


def test_target_groups():
    assert check(svc("T1", "장애인 혜택"), cond("T1", JA0328="Y")).result == "fail"
    assert check(svc("T2", "누구나"), cond("T2", JA0328="Y", JA0322="Y")).result == "pass"   # 해당사항없음
    assert check(svc("T3", "직장인 혜택"), cond("T3", JA0326="Y", JA0327="Y")).result == "pass"
    assert check(svc("T4", "무주택 혜택"), cond("T4", JA0412="Y")).result == "pass"
    assert check(svc("T5", "다자녀 혜택"), cond("T5", JA0411="Y")).result == "fail"
    assert check(svc("T6", "농업인 혜택"), cond("T6", JA0313="Y")).result == "fail"
    unknown = {k: v for k, v in OWNER.items() if k != "special_status"}
    assert check(svc("T6", "농업인 혜택"), cond("T6", JA0313="Y"), unknown).missing == ["special_status"]


def test_income_band():
    poor = cond("I1", JA0201="Y", JA0202="Y")
    assert check(svc("I1", "저소득 혜택"), poor).result == "fail"
    assert check(svc("I1", "저소득 혜택"), poor, {**OWNER, "income_band": "51~75%"}).result == "pass"
    assert check(svc("I1", "저소득 혜택"), poor, {k: v for k, v in OWNER.items() if k != "income_band"}
                 ).missing == ["income_band"]


def test_business_only_services():
    shop = svc("B1", "소상공인 혜택", users="소상공인")
    assert check(shop).result == "fail"
    assert check(shop, profile={**OWNER, "employment_types": ["개인사업자"]}).result == "pass"
    assert check(shop, profile={**OWNER, "planned_events": ["창업"]}).result == "pass"
    assert check(shop, profile={k: v for k, v in OWNER.items() if k != "employment_types"}
                 ).missing == ["employment_types"]
    assert check(svc("B2", "음식점 혜택"), cond("B2", JA1201="Y")).result == "fail"
    assert check(svc("B3", "가구 혜택", users="개인||소상공인")).result == "pass"


def test_a_fail_wins_over_an_unknown():
    s = check(svc("X1", "서울 혜택", agency="서울특별시", kind="광역시도"), cond("X1", JA0201="Y"),
              {k: v for k, v in OWNER.items() if k != "income_band"})
    assert s.result == "fail"


# --- items -------------------------------------------------------------------------------------


@pytest.fixture
def gov(policy_conn):
    seed_sources(policy_conn)
    return next(s for s in policy_repo.list_sources(policy_conn) if s["key"] == "gov24.services")


@pytest.fixture
def put_catalog(policy_conn, gov):
    def put(services, conditions=()):
        return policy_repo.sync_catalog_entries(policy_conn, gov["id"], gov24.to_rows(services, list(conditions)))
    return put


def basic_catalog():
    return [svc("A1", "아동수당", 지원대상="○ 만 8세 미만 아동"),
            svc("S1", "서울 청년수당", agency="서울특별시", kind="광역시도", code="6110000"),
            svc("B1", "저소득 바우처")], [cond("A1", JA0110=0, JA0111=7), cond("B1", JA0201="Y")]


def test_refresh_makes_items_of_what_may_apply(policy_conn, me_conn, put_catalog):
    profile_repo.set_profile_values(me_conn, OWNER)
    put_catalog(*basic_catalog())
    stats = catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert stats["pass"] == 1 and stats["fail"] == 2 and stats["new_items"] == 1
    [item] = policy_repo.list_items(policy_conn)
    assert item["title"] == "아동수당" and item["domain"] == "benefit" and item["kind"] == "benefit"
    assert item["status"] == "시행중" and item["summary"] == "아동수당 지원"
    cat = item["body"]["catalog"]
    assert cat["service_id"] == "A1" and cat["facts"]["age_to"] == 7 and "A1" in cat["url"]
    assert item["body"]["benefit"]["text"] == "○ 매월 현금 10만원 지급"
    assert item["body"]["benefit"]["quote_verified"] is True
    assert item["body"]["actions"][0]["due_text"] == "상시신청"
    assert all(e["verified"] for e in policy_repo.list_evidence(policy_conn, item["id"]))
    [source] = policy_repo.list_item_sources(policy_conn, item["id"])
    doc = policy_repo.get_document(policy_conn, source["document_id"])
    assert doc["status"] == "extracted" and doc["format"] == "txt"
    text = config.data_path(source["section_text_path"]).read_text(encoding="utf-8")
    assert text.startswith("서비스명: 아동수당") and "[지원 대상]\n○ 만 8세 미만 아동" in text
    entry = next(e for e in policy_repo.list_catalog_entries(policy_conn) if e["ext_id"] == "A1")
    assert entry["item_id"] == item["id"] and entry["item_hash"] == entry["content_hash"]

    again = catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert again["new_items"] == 0 and again["updated_items"] == 0


def test_a_changed_service_updates_its_item_and_a_gone_one_ends_it(policy_conn, me_conn, put_catalog):
    profile_repo.set_profile_values(me_conn, OWNER)
    services, conditions = basic_catalog()
    put_catalog(services, conditions)
    catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    services[0] = {**services[0], "지원내용": "○ 매월 현금 20만원 지급"}
    put_catalog(services, conditions)
    stats = catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert stats["updated_items"] == 1
    [item] = policy_repo.list_items(policy_conn)
    assert item["current_version"] == 2 and "20만원" in item["body"]["benefit"]["text"]
    versions = policy_repo.list_versions(policy_conn, item["id"])
    assert versions[0]["change_summary"] == "정부24에서 지원 내용이(가) 바뀌었습니다."

    put_catalog(services[1:], conditions[1:])
    stats = catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert stats["ended_items"] == 1
    ended = policy_repo.get_item(policy_conn, item["id"])
    assert ended["status"] == "종료" and ended["ended_reason"] == catalog.ENDED_REASON

    put_catalog(services, conditions)  # back in the listing
    catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert policy_repo.get_item(policy_conn, item["id"])["status"] == "시행중"


def test_decisive_questions_are_opened_and_taken_back(policy_conn, me_conn, put_catalog, monkeypatch):
    monkeypatch.setenv("LIFE_CATALOG_QUESTION_MIN", "2")
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990})
    put_catalog([svc("G1", "고양 혜택", agency="경기도 고양시", kind="시군구", code="1"),
                 svc("G2", "수원 혜택", agency="경기도 수원시", kind="시군구", code="2"),
                 svc("F1", "농업인 혜택")], [cond("F1", JA0313="Y")])
    stats = catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert stats["waiting"] == 2 and stats["questions"] == 1
    [q] = benefit_repo.list_questions(me_conn)
    assert q["field_key"] == "region_sido" and q["item_id"] is None
    assert q["text"] == catalog.QUESTION_TEXT["region_sido"] and "2건" in q["why"]
    # one service waits on special_status: too few to ask, so it goes on to the triage
    assert [i["title"] for i in policy_repo.list_items(policy_conn)] == ["농업인 혜택"]

    profile_repo.set_profile_values(me_conn, {"region_sido": "경기도"})  # filled in on the form
    catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    [q] = benefit_repo.list_questions(me_conn)
    assert q["field_key"] == "region_sigungu"

    benefit_repo.dismiss_question(me_conn, q["id"])  # the owner would rather not say
    stats = catalog.refresh(policy_conn, me_conn, as_of=AS_OF)
    assert benefit_repo.list_questions(me_conn) == [] and stats["new_items"] == 2


def keep_all(prompt, files):
    keys = re.findall(r'"key": "([^"]+)"', prompt)
    return {"results": [{"item_key": k, "keep": True, "why": "대상일 수 있음", "used_fields": []} for k in keys]}


def test_match_rules_out_catalog_items_by_code_and_sends_a_slim_item(policy_conn, me_conn, put_catalog):
    profile_repo.set_profile_values(me_conn, OWNER)
    put_catalog([svc("A1", "아동수당"), svc("G1", "고양 출산축하금", agency="경기도 고양시", kind="시군구")],
                [cond("A1", JA0110=0, JA0111=7)])
    seen = []

    def judge(prompt, files):
        seen.append((prompt, files))
        keys = re.findall(r"^- (\S+): sources/\d+\.txt$", prompt, flags=re.M)
        return {"results": [{"item_key": k, "verdict": "해당", "headline": "아동수당 신청", "why": "자녀 4세",
                             "importance": 1, "used_fields": ["children_birth_years"], "todo": [],
                             "missing": [], "quotes": []} for k in keys]}

    fp = FakeProvider({"triage": keep_all, "judge": judge})
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=AS_OF)
    assert stats["catalog"]["new_items"] == 2 and stats["triaged"] == 2 and stats["judged"] == 2
    assert [c["task"] for c in fp.calls] == ["triage", "judge"]
    prompt, files = seen[0]
    assert '"source": "정부24 서비스 목록"' in prompt and "facts" not in prompt and "digest" not in prompt
    assert sorted(t.split("\n")[0] for t in files.values()) == ["서비스명: 고양 출산축하금", "서비스명: 아동수당"]
    national, local = policy_repo.list_items(policy_conn)
    m_national = benefit_repo.get_match(me_conn, national["id"], 1)
    m_local = benefit_repo.get_match(me_conn, local["id"], 1)
    assert "children_ages" in m_national["deps"] and "region_sido" not in m_national["deps"]
    assert m_local["deps"]["region_sigungu"] == "고양시 일산동구"

    # Moving to Seoul: the 고양 verdict no longer stands and the code rules it out without a
    # model; the national one keeps its verdict.
    profile_repo.set_profile_values(me_conn, {"region_sido": "서울특별시", "region_sigungu": "광진구"})
    fp = FakeProvider()
    stats = match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=AS_OF)
    assert fp.calls == [] and stats["kept"] == 1 and stats["prefiltered"] == 1
    m_local = benefit_repo.get_match(me_conn, local["id"], 1)
    assert m_local["verdict"] == "비해당" and m_local["stage"] == "prefilter"
    assert "다른 지역(경기도 고양시)" in m_local["why"]
