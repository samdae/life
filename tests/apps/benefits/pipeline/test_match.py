import json
import re
from datetime import date

import pytest

from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget, LLMError, LLMOutputError, LLMQuotaError
from life.apps.benefits.pipeline import match as match_mod
from life.apps.benefits.pipeline.match import match_all, pending_count, source_text_for_item

GOOD_QUOTE = "월세액의 15%를 세액공제"


def result(key, verdict="해당", **over):
    r = {"item_key": key, "verdict": verdict, "headline": "월세 공제 신청", "why": "총급여 때문",
         "importance": 1, "used_fields": ["housing_type"],
         "todo": [{"text": "서류 제출", "due": "2026-12-31", "documents": ["계약서"]}],
         "missing": [], "quotes": [{"claim": "15%", "quote": GOOD_QUOTE}]}
    r.update(over)
    return r


def judge_all(**over):
    def fn(prompt, files):
        keys = re.findall(r"^- (\S+): sources/\d+\.txt$", prompt, flags=re.M)
        return {"results": [result(k, **over) for k in keys]}
    return fn


@pytest.fixture
def profile(me_conn):
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})


def two_items(put_item, extracted):
    a = put_item(extracted())
    b = put_item(extracted(title="아동수당 지급 제도", summary="아동에게 지급"), url="https://x/b")
    return a, b


def test_empty_profile_skipped(policy_conn, me_conn, put_item, extracted):
    put_item()
    fp = FakeProvider()
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["skipped"] == "empty_profile" and fp.calls == []
    assert pending_count(policy_conn, me_conn) == 0


def test_prefilter_fails_hard_verified(policy_conn, me_conn, put_item, extracted):
    item = put_item()
    profile_repo.set_profile_values(me_conn, {"total_salary": 90_000_000})
    fp = FakeProvider()
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["prefiltered"] == 1 and fp.calls == [] and r["pending"] == 0
    m = benefit_repo.get_match(me_conn, item["id"], 1)
    assert m["verdict"] == "비해당" and m["stage"] == "prefilter" and m["importance"] == 3
    assert "총급여 8천만원 이하" in m["why"] and "90000000" in m["why"]
    assert m["deps"] == {"total_salary": 90_000_000}


def test_unverified_condition_does_not_prefilter(policy_conn, me_conn, put_item, extracted):
    e = extracted()
    e["conditions"][0]["quote"] = "원문에 없는 구절입니다"
    put_item(e)
    profile_repo.set_profile_values(me_conn, {"total_salary": 90_000_000})
    fp = FakeProvider({"judge": judge_all()})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["prefiltered"] == 0 and r["judged"] == 1


def test_amendments_skip_prefilter(policy_conn, me_conn, put_item, extracted, mk_doc):
    item = put_item()
    from life.core.llm.provider import Budget as B
    from life.apps.benefits.pipeline.upsert import upsert_extracted
    d, s, t = mk_doc(url="https://o/1", source_key="press", kind="board")
    upsert_extracted(policy_conn, FakeProvider({"resolve": {"decisions": [
        {"new_index": 0, "relation": "update", "match_key": item["key"], "change_summary": "x"}]}}),
        [extracted(status="예고")], document=d, section=s, section_text=t, domain="tax", budget=B(3))
    profile_repo.set_profile_values(me_conn, {"total_salary": 90_000_000})
    fp = FakeProvider({"judge": judge_all(verdict="불확실")})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["prefiltered"] == 0 and r["judged"] == 1


def test_llm_judge_saves_everything(policy_conn, me_conn, put_item, extracted, profile):
    item = put_item()
    resp = judge_all(
        verdict="정보부족", used_fields=["housing_type", "not_a_field"],
        missing=[{"field": "monthly_rent", "question": "월세는 얼마인가요?"},
                 {"field": "is_homeless", "question": "무주택인가요?"},
                 {"field": None, "question": "계약서가 있나요?"}],
        quotes=[{"claim": "a", "quote": GOOD_QUOTE}, {"claim": "b", "quote": "지어낸 구절이 여기에 있다"}])
    fp = FakeProvider({"judge": resp})
    b = Budget(5)
    r = match_all(policy_conn, me_conn, fp, budget=b)
    assert (r["judged"], r["questions"], r["pending"], r["stopped"]) == (1, 3, 0, None) and b.used == 1
    m = benefit_repo.get_match(me_conn, item["id"], 1)
    assert m["stage"] == "llm" and m["unverified"] is True
    assert m["todo"] == [{"text": "서류 제출", "due": "2026-12-31", "documents": ["계약서"], "unverified": True}]
    assert set(m["deps"]) == {"housing_type", "total_salary", "monthly_rent", "is_homeless"}
    assert m["deps"]["housing_type"] is None
    qs = {q["text"]: q for q in benefit_repo.list_questions(me_conn)}
    assert qs["월세는 얼마인가요?"]["field_key"] == "monthly_rent"
    assert qs["무주택인가요?"]["field_key"] is None
    assert qs["계약서가 있나요?"]["item_id"] == item["id"] and qs["계약서가 있나요?"]["why"] == item["title"]
    call = fp.calls[0]
    assert call["tier"] == "smart" and "sources/1.txt" in call["files"]
    assert f"- {item['key']}: sources/1.txt" in call["prompt"]
    assert "total_salary" in call["prompt"] and item["key"] in call["prompt"]
    assert "없음" in call["prompt"]
    assert GOOD_QUOTE in call["files"]["sources/1.txt"]


def test_verified_quotes_and_answered_questions(policy_conn, me_conn, put_item, extracted, profile):
    item = put_item()
    qid = benefit_repo.open_question(me_conn, text="계약서가 있나요?", item_id=item["id"])
    benefit_repo.answer_question(me_conn, qid, "네")
    item = put_item(extracted(title="아동수당 지급 제도"), url="https://x/b")
    fp = FakeProvider({"judge": judge_all()})
    match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert "- 질문: 계약서가 있나요? / 답: 네" in fp.calls[0]["prompt"]
    assert benefit_repo.get_match(me_conn, item["id"], 1)["unverified"] is False


def test_kept_then_rejudge_on_dep_change(policy_conn, me_conn, put_item, extracted, profile):
    item = put_item()
    fp = FakeProvider({"judge": judge_all()})
    match_all(policy_conn, me_conn, fp, budget=Budget(5))
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["kept"] == 1 and len(fp.calls) == 1
    profile_repo.set_profile_values(me_conn, {"focus_note": "무관한 메모"})
    assert match_all(policy_conn, me_conn, fp, budget=Budget(5))["kept"] == 1
    assert pending_count(policy_conn, me_conn) == 0
    profile_repo.set_profile_values(me_conn, {"housing_type": "월세"})
    assert pending_count(policy_conn, me_conn) == 1
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["judged"] == 1 and len(fp.calls) == 2
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5), force=True)
    assert r["kept"] == 0 and r["judged"] == 1 and len(fp.calls) == 3


def judged_at(me_conn, stamp):
    me_conn.execute("UPDATE matches SET created_at=?", (stamp,))
    me_conn.commit()


def step(due, text="신고"):
    return {"text": text, "due": due, "documents": []}


def test_verdict_is_written_again_once_one_of_its_dates_has_passed(policy_conn, me_conn, put_item,
                                                                   extracted, profile):
    item = put_item()
    fp = FakeProvider({"judge": [
        judge_all(todo=[step("2026-12-10", "11월분 신고"), step("2027-01-11", "12월분 신고")]),
        judge_all(todo=[step("2027-01-11", "12월분 신고")])]})
    match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=date(2026, 12, 3))
    judged_at(me_conn, "2026-12-03T00:00:00Z")
    # the last day itself is still ahead
    assert match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=date(2026, 12, 10))["kept"] == 1
    assert pending_count(policy_conn, me_conn, as_of=date(2026, 12, 11)) == 1
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=date(2026, 12, 11))
    assert r["judged"] == 1 and len(fp.calls) == 2 and r["pending"] == 0
    assert "오늘 날짜: 2026-12-11" in fp.calls[1]["prompt"]
    assert [t["due"] for t in benefit_repo.get_match(me_conn, item["id"], 1)["todo"]] == ["2027-01-11"]


def test_date_already_past_when_judged_does_not_ask_again(policy_conn, me_conn, put_item, extracted,
                                                          profile):
    put_item()
    fp = FakeProvider({"judge": judge_all(todo=[step("2026-12-01")])})
    match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=date(2026, 12, 3))
    judged_at(me_conn, "2026-12-03T00:00:00Z")
    assert pending_count(policy_conn, me_conn, as_of=date(2026, 12, 20)) == 0
    assert match_all(policy_conn, me_conn, fp, budget=Budget(5), as_of=date(2026, 12, 20))["kept"] == 1
    assert len(fp.calls) == 1


def test_judged_day_is_the_local_day():
    assert match_mod._local_day("2026-12-10T15:30:00Z") == "2026-12-11"  # 00:30 in Seoul
    assert match_mod._local_day("2026-12-10T14:59:59Z") == "2026-12-10"
    assert match_mod._local_day(None) == "" and match_mod._local_day("어제") == ""
    late = {"created_at": "2026-12-10T15:30:00Z", "todo": [{"due": "2026-12-10"}]}
    assert match_mod.todo_out_of_date(late, "2026-12-12") is False  # written on the 11th, local time
    early = {"created_at": "2026-12-10T01:00:00Z", "todo": [{"due": "2026-12-10"}, {"due": None}]}
    assert match_mod.todo_out_of_date(early, "2026-12-10") is False
    assert match_mod.todo_out_of_date(early, "2026-12-11") is True
    assert match_mod.todo_out_of_date({"created_at": "2026-12-10T01:00:00Z", "todo": []}, "2027-01-01") is False


def test_questions_open_a_few_at_a_time(policy_conn, me_conn, put_item, extracted, profile, monkeypatch):
    monkeypatch.setenv("LIFE_MAX_OPEN_QUESTIONS", "3")
    a = put_item(extracted(title="가나다 제도", summary="1"))
    b = put_item(extracted(title="라마바 지원", summary="2"), url="https://x/b")

    def judge(prompt, files):
        return {"results": [
            result(a["key"], verdict="정보부족", importance=2, todo=[], missing=[
                {"field": None, "question": "가 질문 1?"}, {"field": None, "question": "가 질문 2?"}]),
            result(b["key"], verdict="정보부족", importance=1, todo=[], missing=[
                {"field": None, "question": "라 질문 1?"},
                {"field": "monthly_rent", "question": "월세는 얼마인가요?"}])]}

    fp = FakeProvider({"judge": judge})
    assert match_all(policy_conn, me_conn, fp, budget=Budget(5))["questions"] == 3
    # the more important item is asked about first; one question of the other is held back
    assert {q["text"] for q in benefit_repo.list_questions(me_conn)} == \
        {"라 질문 1?", "월세는 얼마인가요?", "가 질문 1?"}
    assert match_all(policy_conn, me_conn, fp, budget=Budget(5))["questions"] == 0
    rent = [q for q in benefit_repo.list_questions(me_conn) if q["field_key"] == "monthly_rent"][0]
    benefit_repo.dismiss_question(me_conn, rent["id"])
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["kept"] == 2 and r["questions"] == 1 and len(fp.calls) == 1
    assert "가 질문 2?" in {q["text"] for q in benefit_repo.list_questions(me_conn)}


def test_question_no_verdict_asks_any_more_is_taken_back(policy_conn, me_conn, put_item, extracted,
                                                         profile):
    put_item()
    fp = FakeProvider({"judge": [
        judge_all(verdict="정보부족", todo=[], missing=[{"field": None, "question": "계약서가 있나요?"}]),
        judge_all(verdict="비해당", todo=[])]})
    match_all(policy_conn, me_conn, fp, budget=Budget(5))
    own = benefit_repo.open_question(me_conn, text="항목과 상관없는 질문?")
    assert len(benefit_repo.list_questions(me_conn)) == 2
    # while the item waits to be judged again, its question stays
    profile_repo.set_profile_values(me_conn, {"housing_type": "월세"})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(0))
    assert r["stopped"] == "budget" and len(benefit_repo.list_questions(me_conn)) == 2
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["judged"] == 1 and r["questions"] == 0
    assert [q["id"] for q in benefit_repo.list_questions(me_conn)] == [own]


def test_batches_and_queue_order(policy_conn, me_conn, put_item, extracted, profile, monkeypatch):
    monkeypatch.setenv("LIFE_JUDGE_BATCH", "2")
    a = put_item(extracted(title="가나다 제도", summary="1"))
    b = put_item(extracted(title="라마바 지원", summary="2"), url="https://x/b")
    c = put_item(extracted(title="사아자 혜택", summary="3"), url="https://x/c")
    # b already has a match that becomes invalid: it must come after the never-judged items
    benefit_repo.save_match(me_conn, item_id=b["id"], item_version=1, profile_hash="x", verdict="해당",
                       stage="llm", why="w", deps={"housing_type": "자가"})
    profile_repo.set_profile_values(me_conn, {"housing_type": "월세"})
    fp = FakeProvider({"judge": judge_all()})
    bud = Budget(5)
    r = match_all(policy_conn, me_conn, fp, budget=bud)
    assert len(fp.calls) == 2 and bud.used == 2 and r["judged"] == 3
    first = re.findall(r"^- (\S+): sources", fp.calls[0]["prompt"], flags=re.M)
    assert first == [a["key"], c["key"]]


def test_unknown_keys_ignored_and_omitted_stay_pending(policy_conn, me_conn, put_item, extracted, profile):
    a, b = two_items(put_item, extracted)
    fp = FakeProvider({"judge": {"results": [result("tax.nope"), result(a["key"])]}})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["judged"] == 1 and r["pending"] == 1
    assert benefit_repo.get_match(me_conn, b["id"], 1) is None
    assert pending_count(policy_conn, me_conn) == 1


@pytest.mark.parametrize("exc,label", [(LLMQuotaError("q"), "quota"), (LLMError("down"), "llm_error")])
def test_stops(policy_conn, me_conn, put_item, extracted, profile, monkeypatch, exc, label):
    monkeypatch.setenv("LIFE_JUDGE_BATCH", "1")
    two_items(put_item, extracted)
    fp = FakeProvider({"judge": exc})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["stopped"] == label and len(fp.calls) == 1 and r["pending"] == 2


def test_budget_stop(policy_conn, me_conn, put_item, extracted, profile, monkeypatch):
    monkeypatch.setenv("LIFE_JUDGE_BATCH", "1")
    two_items(put_item, extracted)
    fp = FakeProvider({"judge": judge_all()})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(1))
    assert r["stopped"] == "budget" and r["judged"] == 1 and r["pending"] == 1


def test_output_error_skips_batch(policy_conn, me_conn, put_item, extracted, profile, monkeypatch):
    monkeypatch.setenv("LIFE_JUDGE_BATCH", "1")
    a, b = two_items(put_item, extracted)
    fp = FakeProvider({"judge": [LLMOutputError("bad"), judge_all()]})
    r = match_all(policy_conn, me_conn, fp, budget=Budget(5))
    assert r["stopped"] is None and r["judged"] == 1 and r["pending"] == 1


def test_source_text_for_item(policy_conn, put_item, extracted):
    long = "\n".join(f"앞줄 {i:03d} 채우기 문장" for i in range(200))
    text = long + "\n" + "총급여 8,000만원 이하 무주택 세대주는 월세액의 15%를 세액공제 받을 수 있습니다." + \
        "\n임대차계약서 사본과 현금영수증을 제출해야 합니다.\n" + long
    item = put_item(extracted(), text=text)
    windows, full = source_text_for_item(policy_conn, item, max_chars=800)
    assert full == text and len(windows) <= 800 and GOOD_QUOTE in windows
    # fallback to item_sources when there is no evidence
    policy_conn.execute("DELETE FROM item_evidence")
    policy_conn.commit()
    w2, f2 = source_text_for_item(policy_conn, item, max_chars=800)
    assert f2 == text and w2 == text[:800]
    policy_conn.execute("DELETE FROM item_sources")
    policy_conn.commit()
    assert source_text_for_item(policy_conn, item, max_chars=800) == ("", "")
