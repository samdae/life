"""The home chat (life.assistant.chat): one call per message, proposals applied only when ticked."""

from __future__ import annotations

import json

import pytest

from life.apps.benefits.repo import member as benefit_repo
from life.assistant.chat import chat
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.core.profile import repo as profile_repo
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

from tests.assistant.builder.helpers import ledger_spec, wedding_spec
from tests.assistant.chat.helpers import answer, run_turn, value


def test_values_need_the_owners_own_words(me_conn):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990})
    fp = FakeProvider({"chat": answer(values=[
        value("employment_types", ["프리랜서(3.3% 원천징수)"], "IT 프리랜서로 일하고"),
        value("region_sido", "경기도", "경기도 고양에 살아"),
        value("household_size", 3, "셋이서 살아요"),  # not what was written: dropped
        value("birth_year", 1990, "90년생"),  # same as now: dropped
        value("children_birth_years", "많음", "IT 프리랜서로 일하고"),  # does not fit the field: dropped
    ])})
    turn = run_turn(me_conn, "나 90년생이고 IT 프리랜서로 일하고 경기도 고양에 살아", fp)
    assert turn["status"] == "done"
    values = turn["reply"]["values"]
    assert [v["field"] for v in values] == ["employment_types", "region_sido"]
    assert values[0]["display"] == "프리랜서(3.3% 원천징수)" and values[0]["current"] is None
    call = fp.calls[0]
    assert call["tier"] == "normal"
    assert "region_sido: 사는 곳(시·도)" in call["prompt"]  # asked for while it is empty
    assert profile_repo.get_profile(me_conn).get("region_sido") is None  # nothing saved before apply


def test_apply_saves_only_what_was_ticked_and_only_once(me_conn):
    fp = FakeProvider({"chat": answer(values=[
        value("employment_types", ["프리랜서(3.3% 원천징수)"], "IT 프리랜서로 일하고"),
        value("region_sido", "경기도", "경기도 고양에 살아"),
    ])})
    turn = run_turn(me_conn, "IT 프리랜서로 일하고 경기도 고양에 살아", fp)
    out = chat.apply_turn(me_conn, turn["id"], field_keys=["region_sido"], question_ids=[],
                          record_indexes=[], build=False)
    assert out["saved"] == 1 and out["app_id"] is None
    profile = profile_repo.get_profile(me_conn)
    assert profile["region_sido"] == "경기도" and "employment_types" not in profile
    assert chat_repo.get_chat_turn(me_conn, turn["id"])["applied"]["fields"] == ["region_sido"]
    with pytest.raises(chat.ChatStateError):
        chat.apply_turn(me_conn, turn["id"], field_keys=["employment_types"], question_ids=[],
                        record_indexes=[], build=False)


def test_answers_to_open_questions(me_conn):
    qid = benefit_repo.open_question(me_conn, text="올해 이사할 계획이 있나요?")
    fp = FakeProvider({"chat": answer(answers=[
        {"question_id": qid, "answer": "내년 봄에 이사할 예정", "quote": "내년 봄에 이사 가"},
        {"question_id": 999, "answer": "없는 질문", "quote": "내년 봄에 이사 가"},
    ])})
    turn = run_turn(me_conn, "아 그리고 내년 봄에 이사 가", fp)
    assert [a["question_id"] for a in turn["reply"]["answers"]] == [qid]
    assert f"[질문 {qid}]" in fp.calls[0]["prompt"]
    chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[qid], record_indexes=[], build=False)
    assert benefit_repo.get_question(me_conn, qid)["status"] != "open"


def test_ask_and_open_and_earlier_turns(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(ledger_spec()))
    fp = FakeProvider({"chat": [answer(reply="첫 답"),
                                answer(ask="프리랜서도 근로장려금을 받을 수 있나?", open=f"app:{app_id}"),
                                answer(open="nowhere")]})
    run_turn(me_conn, "안녕", fp)
    turn = run_turn(me_conn, "근로장려금 나도 받아?", fp)
    reply = turn["reply"]
    assert chat_repo.get_ask(me_conn, reply["ask_id"])["question"] == "프리랜서도 근로장려금을 받을 수 있나?"
    assert reply["open"] == {"url": f"/apps/{app_id}", "label": "가계부"}
    assert "사용자: 안녕\n봇: 첫 답" in fp.calls[1]["prompt"]  # the earlier turn is given
    assert f"[앱 {app_id}]" in fp.calls[1]["prompt"]
    assert run_turn(me_conn, "아무거나", fp)["reply"]["open"] is None


def test_records_for_apps(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(ledger_spec()))
    rec = {"action": "add", "app_id": app_id, "record_id": None, "collection": "main",
           "values_json": json.dumps({"day": "2026-12-07", "amount": 15000, "category": "병원비"}),
           "quote": "어제 병원비 15000원"}
    bad = {**rec, "values_json": json.dumps({"category": "병원비"})}
    made_up = {**rec, "quote": "오늘 약값 3000원"}
    fp = FakeProvider({"chat": answer(records=[rec, bad, made_up, {**rec, "app_id": 77},
                                               {**rec, "collection": "nope"}])})
    turn = run_turn(me_conn, "어제 병원비 15000원 냈어", fp)
    records = turn["reply"]["records"]
    assert len(records) == 1 and records[0]["display"][1] == ["금액", "15,000원"]
    assert records[0]["collection"] == "main"
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[0], build=False)
    assert out["recorded"] == 1
    saved = app_repo.list_records(me_conn, app_id)[0]
    assert saved["values"]["amount"] == 15000 and saved["collection"] == "main"


def test_the_chat_sees_the_newest_records_of_each_app(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    app_repo.add_record(me_conn, app_id, {"title": "스튜디오 촬영", "due": "2026-12-13"}, "tasks")
    for i in range(chat.RECORDS_IN_PROMPT + 5):
        app_repo.add_record(me_conn, app_id, {"title": f"할 일 {i}"}, "tasks")
    app_repo.add_record(me_conn, app_id, {"wedding_day": "2027-05-15"}, "info")
    fp = FakeProvider({"chat": answer(reply="다음 할 일은 스튜디오 촬영이에요.")})
    run_turn(me_conn, "결혼 준비 다음 할 일 뭐야?", fp)
    prompt = fp.calls[0]["prompt"]
    assert "묶음 tasks (여러 건): 할 일" in prompt and "묶음 info (한 건): 기본 정보" in prompt
    assert '"wedding_day": "2027-05-15"' in prompt
    assert f"기록 {chat.RECORDS_IN_PROMPT + 6}건 중 최근 {chat.RECORDS_IN_PROMPT}건" in prompt
    mine = prompt.split("## 내 앱")[1].split("## 지난 앱")[0]
    assert "스튜디오 촬영" not in mine  # the oldest one is past the newest 30
    assert "D-3 스튜디오 촬영 · 결혼 준비" not in mine and "스튜디오 촬영 · " in prompt.split("## 다가오는 일")[1]  # its date is coming


def test_a_record_for_a_single_collection_changes_its_one_record(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    app_repo.add_record(me_conn, app_id, {"wedding_day": "2027-05-15", "place": "강남"}, "info")
    rec = {"action": "add", "app_id": app_id, "record_id": None, "collection": "info",
           "values_json": json.dumps({"wedding_day": "2027-06-12"}),
           "quote": "식 날짜 6월 12일로 바뀌었어"}
    turn = run_turn(me_conn, "식 날짜 6월 12일로 바뀌었어", FakeProvider({"chat": answer(records=[rec])}))
    chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[0], build=False)
    rows = app_repo.list_records(me_conn, app_id, "info")
    assert len(rows) == 1 and rows[0]["values"] == {"wedding_day": "2027-06-12", "place": "강남"}


def test_a_failed_call_marks_the_turn_as_an_error(me_conn):
    turn = run_turn(me_conn, "안녕", FakeProvider({}))
    assert turn["status"] == "error" and "답을 만들지 못했어요" in turn["error"]
    assert chat.process_next(FakeProvider({})) is False  # nothing left in the queue


def test_the_prompt_carries_what_the_apps_tell_and_what_is_coming(me_conn, policy_conn, seeded_briefing):
    fp = FakeProvider({"chat": answer()})
    run_turn(me_conn, "월세 공제 신청했어", fp)
    prompt = fp.calls[0]["prompt"]
    notes = prompt.split("## 앱이 알려 준 것")[1].split("## 다가오는 일")[0]
    assert "### 정부 혜택" in notes and f"- [혜택 {seeded_briefing['item_id']}] 월세 세액공제를 신청하세요" in notes
    assert "### 주식칼럼" in notes and "stocks.trend" in notes and "(찾아본 종목 없음)" in notes
    coming = prompt.split("## 다가오는 일")[1].split("## 열 수 있는 화면")[0]
    assert f"- [i{seeded_briefing['item_id']}-due-{seeded_briefing['due']} | {seeded_briefing['due']}] D-5 " in coming
    assert "{{" not in prompt
