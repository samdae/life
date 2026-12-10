"""The home chat: records changed and removed by words, finishing a project, asking about it later."""

from __future__ import annotations

import json

from life.assistant.chat import chat
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.core.profile import repo as profile_repo
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

from tests.assistant.builder.helpers import wedding_spec
from tests.assistant.chat.helpers import answer, run_turn


def change(app_id, record_id, values, quote, action="change"):
    return {"action": action, "app_id": app_id, "record_id": record_id, "collection": "tasks",
            "values_json": json.dumps(values, ensure_ascii=False), "quote": quote}


def test_a_record_is_changed_by_words_and_only_when_applied(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    rid = app_repo.add_record(me_conn, app_id, {"title": "드레스 투어", "due": "2026-12-12", "status": "예정"}, "tasks")
    other = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    stranger = app_repo.add_record(me_conn, other, {"title": "남의 기록"}, "tasks")
    said = "드레스 투어 끝났어. 날짜는 지워줘"
    fp = FakeProvider({"chat": answer(records=[
        change(app_id, rid, {"status": "완료", "due": None}, "드레스 투어 끝났어"),
        change(app_id, rid, {"status": "예정"}, "드레스 투어 끝났어"),  # no change: dropped
        change(app_id, rid, {"title": None}, "드레스 투어 끝났어"),  # empties a required field: dropped
        change(app_id, stranger, {"status": "완료"}, "드레스 투어 끝났어"),  # another app's record: dropped
        change(app_id, 999, {"status": "완료"}, "드레스 투어 끝났어"),  # no such record: dropped
        change(app_id, rid, {"status": "보류"}, "드레스 투어 끝났어"),  # not an option: dropped
    ])})
    turn = run_turn(me_conn, said, fp)
    assert "#" + str(rid) in fp.calls[0]["prompt"]  # the chat sees the record ids
    records = turn["reply"]["records"]
    assert len(records) == 1
    assert records[0]["action"] == "change" and records[0]["record_id"] == rid and records[0]["title"] == "드레스 투어"
    assert records[0]["display"] == [["언제까지", "2026-12-12", "(비움)"], ["상태", "예정", "완료"]]
    assert app_repo.get_record(me_conn, rid)["values"]["status"] == "예정"  # nothing before apply
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[0], build=False)
    assert out["changed"] == 1 and out["recorded"] == 0
    assert app_repo.get_record(me_conn, rid)["values"] == {"title": "드레스 투어", "status": "완료"}
    assert chat_repo.get_chat_turn(me_conn, turn["id"])["applied"]["changed"] == [rid]


def test_a_record_is_removed_by_words_and_a_gone_one_is_skipped(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    keep = app_repo.add_record(me_conn, app_id, {"title": "본식"}, "tasks")
    gone = app_repo.add_record(me_conn, app_id, {"title": "스튜디오 촬영", "due": "2027-01-10"}, "tasks")
    fp = FakeProvider({"chat": [answer(records=[change(app_id, gone, {}, "스튜디오 예약 취소됐어", "remove")])]})
    turn = run_turn(me_conn, "스튜디오 예약 취소됐어. 지워줘", fp)
    rec = turn["reply"]["records"][0]
    assert rec["action"] == "remove" and rec["title"] == "스튜디오 촬영"
    assert rec["display"] == [["할 일", "스튜디오 촬영"], ["언제까지", "2027-01-10"]]
    app_repo.delete_record(me_conn, gone)  # removed on the basic screen meanwhile
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[0], build=False)
    assert out["removed"] == 0
    turn = run_turn(me_conn, "본식 기록 지워줘", FakeProvider({"chat": answer(records=[
        change(app_id, keep, {}, "본식 기록 지워줘", "remove")])}))
    assert chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[0],
                           build=False)["removed"] == 1
    assert app_repo.list_records(me_conn, app_id) == []


# --- finishing a project, and asking about it later ---------------------------------------------------


def summary(**over) -> dict:
    data = {"title": "2027년 5월 결혼 준비", "summary": "11월부터 준비해서 잘 끝냈어요.",
            "highlights": ["예식장: 강남 OO홀", "  ", "스드메 300만원"], "values": []}
    data.update(over)
    return data


def test_finishing_proposes_the_profile_values_the_end_of_it_changes(me_conn):
    profile_repo.set_profile_values(me_conn, {"marital_status": "미혼", "planned_events": ["결혼", "이사"]})
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    app_repo.add_record(me_conn, app_id, {"title": "본식", "status": "완료"}, "tasks")
    found = [
        {"field": "marital_status", "value_json": '"기혼"', "quote": '"title": "본식", "status": "완료"'},
        {"field": "planned_events", "value_json": '["이사"]', "quote": "결혼 준비 끝났어"},
        {"field": "spouse_birth_year", "value_json": "1994", "quote": "배우자는 1994년생"},  # quoted nowhere
        {"field": "marital_status_x", "value_json": '"기혼"', "quote": "결혼 준비 끝났어"},  # no such field
    ]
    fp = FakeProvider({"chat": answer(finish=app_id, values=[
        {"field": "marital_status", "value_json": '"사실혼"', "quote": "결혼 준비 끝났어"}]),
        "finish": summary(values=found)})
    turn = run_turn(me_conn, "결혼 준비 끝났어, 마무리해줘", fp)
    prompt = fp.calls[1]["prompt"]
    assert "marital_status (choice)" in prompt and "marital_status: 미혼" in prompt  # dictionary and profile
    got = {v["field"]: v for v in turn["reply"]["values"]}
    assert set(got) == {"marital_status", "planned_events"}
    assert got["marital_status"]["value"] == "기혼" and got["marital_status"]["source"] == "finish"  # finish wins
    assert got["marital_status"]["current"] == "미혼" and got["planned_events"]["value"] == ["이사"]
    assert "values" not in turn["reply"]["finish"]
    chat.apply_turn(me_conn, turn["id"], field_keys=["marital_status"], question_ids=[], record_indexes=[],
                    build=False, finish=True)
    profile = profile_repo.get_profile(me_conn)
    assert profile["marital_status"] == "기혼" and profile["planned_events"] == ["결혼", "이사"]  # only the ticked
    assert app_repo.get_app(me_conn, app_id)["status"] == "archived"


def test_finishing_writes_a_summary_and_archives_only_when_applied(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec({**wedding_spec(), "keywords": ["신혼부부"]}))
    app_repo.add_record(me_conn, app_id, {"title": "예식장 계약", "status": "완료"}, "tasks")
    app_repo.add_record(me_conn, app_id, {"title": "신혼여행", "status": "예정"}, "tasks")
    fp = FakeProvider({"chat": answer(reply="정리해 볼게요.", finish=app_id), "finish": summary()})
    turn = run_turn(me_conn, "결혼 준비 끝났어, 마무리해줘", fp)
    assert [(c["task"], c["tier"]) for c in fp.calls] == [("chat", "normal"), ("finish", "normal")]
    prompt = fp.calls[1]["prompt"]
    assert "- 할 일: 2건 (완료 1건)" in prompt and '"title": "예식장 계약"' in prompt
    end = turn["reply"]["finish"]
    assert end["app_id"] == app_id and end["title"] == "2027년 5월 결혼 준비"
    assert end["highlights"] == ["예식장: 강남 OO홀", "스드메 300만원"]  # the empty line dropped
    assert ["할 일", "2건 (완료 1건)"] in end["facts"]
    assert app_repo.get_app(me_conn, app_id)["status"] == "active"  # nothing before apply
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=False,
                          finish=True)
    assert out["finished"] == app_id
    app = app_repo.get_app(me_conn, app_id)
    assert app["status"] == "archived" and app["finished_at"]
    assert app["summary"]["summary"] == "11월부터 준비해서 잘 끝냈어요." and app["summary"]["facts"] == end["facts"]
    assert len(app_repo.list_records(me_conn, app_id)) == 2  # the records stay


def test_finishing_is_left_out_when_not_ticked_or_the_app_is_unknown(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    fp = FakeProvider({"chat": [answer(finish=app_id), answer(finish=404)], "finish": RuntimeError("한도")})
    turn = run_turn(me_conn, "결혼 준비 마무리해줘", fp)
    assert turn["reply"]["finish"] is None and "정리하지 못했어요" in turn["reply"]["finish_error"]
    turn = run_turn(me_conn, "없는 앱 마무리해줘", fp)
    assert turn["reply"]["finish_error"] == "마무리할 앱을 찾지 못했어요."
    assert app_repo.get_app(me_conn, app_id)["status"] == "active"


def test_the_chat_sees_finished_apps_and_their_records_when_they_are_named(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(wedding_spec()))
    app_repo.add_record(me_conn, app_id, {"title": "스드메", "status": "완료"}, "tasks")
    app_repo.finish_app(me_conn, app_id, {"title": "2027년 결혼 준비", "summary": "잘 끝냈어요.",
                                         "highlights": [], "facts": [["할 일", "1건 (완료 1건)"]]})
    def past_of(fp):
        prompt = fp.calls[0]["prompt"]
        return prompt[prompt.index("## 지난 앱"):prompt.index("## 열 수 있는 화면")]

    fp = FakeProvider({"chat": answer()})
    run_turn(me_conn, "가계부 보여줘", fp)
    past = past_of(fp)
    assert f"[앱 {app_id}]" in past and "(마무리 " in past and "정리: 2027년 결혼 준비 잘 끝냈어요." in past
    assert "· 할 일: 1건 (완료 1건)" in past
    assert '"title": "스드메"' not in past and "lookup으로 찾아요" in past  # not named: no records
    fp = FakeProvider({"chat": answer(reply="300만원 들었어요.", records=[
        {"action": "add", "app_id": app_id, "record_id": None, "collection": "tasks",
         "values_json": '{"title": "x"}', "quote": "결혼식 때 스드메"}])})
    turn = run_turn(me_conn, "결혼식 때 스드메 얼마 들었지?", fp)
    assert '"title": "스드메"' in past_of(fp)  # named by 결혼, so its records come in
    assert turn["reply"]["records"] == []  # a finished app takes no records
