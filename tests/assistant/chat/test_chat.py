"""The home chat (pipeline/chat.py): one call per message, proposals applied only when ticked."""

from __future__ import annotations

import json

import pytest

from life.tools.appkit.spec import validate_spec
from life.assistant.chat import repo as chat_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.tools.appkit import repo as app_repo
from life.core.llm.fake import FakeProvider
from life.assistant.chat import chat


def answer(**over) -> dict:
    data = {"reply": "알겠어요.", "values": [], "answers": [], "ask": None, "open": None, "records": [],
            "build": None, "finish": None, "lookup": None}
    data.update(over)
    return data


def value(field, v, quote):
    return {"field": field, "value_json": json.dumps(v, ensure_ascii=False), "quote": quote}


def ledger_spec() -> dict:
    return {
        "name": "가계부", "icon": "💰", "description": "",
        "fields": [
            {"key": "day", "label": "날짜", "type": "date", "options": [], "required": True, "unit": ""},
            {"key": "amount", "label": "금액", "type": "money", "options": [], "required": True, "unit": ""},
            {"key": "category", "label": "분류", "type": "choice", "options": ["식비", "병원비"],
             "required": False, "unit": ""},
        ],
        "views": [{"type": "list", "title": "기록", "field": "day", "op": None, "period": None,
                   "group_by": None}],
        "links": [],
    }


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def wedding_spec() -> dict:
    return {
        "name": "결혼 준비", "icon": "💍", "description": "", "color": "pink",
        "collections": [
            {"key": "info", "label": "기본 정보", "single": True, "fields": [
                f("wedding_day", "결혼식 날", "date"), f("place", "장소", "text")]},
            {"key": "tasks", "label": "할 일", "single": False, "fields": [
                f("title", "할 일", "text", required=True), f("due", "언제까지", "date"),
                f("status", "상태", "choice", options=["예정", "완료"])]},
        ],
        "links": [],
    }


SCREEN = '<main id="a"></main><script>life.list("tasks").then(r => { a.textContent = r.length; });</script>'


def for_model(spec):
    """A spec as the build model writes it (every key its schema asks for)."""
    if not isinstance(spec, dict) or "collections" not in spec:
        return spec
    return {"actions": [], "jobs": [], "accounts": [], **spec,
            "collections": [{"fed_by": "", **c} for c in spec["collections"]]}


def plan(**over) -> dict:
    data = {"reply": "결혼 준비 앱을 만들었어요.", "questions": [], "spec": {**wedding_spec(), "keywords": ["신혼부부", "결혼"]},
            "features": ["할 일 체크", "D-day"], "code_brief": "",
            "seed": [{"collection": "tasks", "values_json": '{"title": "상견례", "status": "예정"}'},
                     {"collection": "tasks", "values_json": '{"status": "예정"}'},  # no title: dropped
                     {"collection": "info", "values_json": '{"wedding_day": "2027-05-15"}'}],
            "screen_brief": "첫 화면에 D-day와 이번 주 할 일.", "shared": False}
    data.update(over)
    data["spec"] = for_model(data["spec"])
    return data


def run_turn(me_conn, message, fp, *, through_plan=True):
    """One turn; a new app's 기획서 is confirmed (만들기) and the turn that makes it is returned."""
    turn_id = chat_repo.create_chat_turn(me_conn, message)
    assert chat.process_next(fp) is True
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    if through_plan and (turn.get("reply") or {}).get("build_plan"):
        made = chat_repo.create_chat_turn(me_conn, chat.PLAN_CONFIRM, plan_turn=turn_id)
        assert chat.process_next(fp) is True
        return chat_repo.get_chat_turn(me_conn, made)
    return turn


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
    assert call["tier"] == "mid"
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
    assert "스튜디오 촬영" not in prompt  # the oldest one is past the newest 30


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


def test_build_plans_then_writes_the_screen_and_makes_the_app_only_when_applied(me_conn):
    fp = FakeProvider({
        "chat": answer(reply="만들어 볼게요.", build={"app_id": None, "request": "결혼 준비 일정과 할 일"}),
        "build": plan(),
        "build_screen": {"html": SCREEN},
    })
    turn = run_turn(me_conn, "결혼 준비 앱 만들어 줘. 할 일 위주로", fp)
    reply = turn["reply"]
    assert [(c["task"], c["tier"]) for c in fp.calls] == [("chat", "mid"), ("build", "smart"), ("build_screen", "smart")]
    assert "되물어도 되는가: 예" in fp.calls[1]["prompt"]
    assert "첫 화면에 D-day와 이번 주 할 일." in fp.calls[2]["prompt"]  # the plan's brief goes to the screen call
    assert '"title": "상견례"' in fp.calls[2]["prompt"]  # and the starter records as a sample
    assert reply["reply"].startswith("기획서대로 만들었어요.")
    first = chat_repo.get_chat_turn(me_conn, turn["plan_turn"])["reply"]
    assert first["reply"] == "만들어 볼게요.\n\n결혼 준비 앱을 만들었어요." and first["build"] is None
    assert first["build_plan"]["features"] == ["할 일 체크", "D-day"]
    b = reply["build"]
    assert b["app_id"] is None and b["screen"] == SCREEN and b["screen_error"] is None and b["dropped"] == []
    assert [s["collection"] for s in b["seed"]] == ["tasks", "info"]
    assert b["summary"][0] == "기본 정보 (한 건): 결혼식 날(날짜), 장소(글)"
    assert app_repo.list_apps(me_conn) == []
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=True)
    app = app_repo.get_app(me_conn, out["app_id"])
    assert app["screen_html"] == SCREEN and app["spec"]["color"] == "pink" and out["seeded"] == 2
    assert app_repo.list_records(me_conn, app["id"], "info")[0]["values"] == {"wedding_day": "2027-05-15"}
    assert chat_repo.get_chat_turn(me_conn, turn["id"])["applied"]["seeded"] == 2


def test_starter_records_can_be_left_out(me_conn):
    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비"}), "build": plan(),
                       "build_screen": {"html": SCREEN}})
    turn = run_turn(me_conn, "결혼 준비 앱", fp)
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=True,
                          seed=False)
    assert out["seeded"] == 0 and app_repo.list_records(me_conn, out["app_id"]) == []


def test_a_new_app_asks_in_rounds_then_shows_a_plan_then_makes_it(me_conn):
    questions = [{"text": "무엇을 같이 챙길까요?", "kind": "multi", "options": ["일정·할 일", "예산·지출", "업체"]},
                 {"text": "결혼식 날짜가 정해졌어요?", "kind": "text", "options": []},
                 {"text": "고를 게 하나뿐", "kind": "single", "options": ["하나"]},  # dropped: no real choice
                 {"text": " ", "kind": "multi", "options": ["가", "나"]}]  # dropped: no question
    ask = plan(reply="몇 가지만 정하고 만들게요.", spec=None, questions=questions)
    fp = FakeProvider({
        "chat": answer(build={"app_id": None, "request": "결혼 준비 앱"}),
        "build": [ask, ask, ask, plan(questions=questions)],  # asked a 4th time: ignored, the spec is used
        "build_screen": {"html": SCREEN},
    })
    turn = run_turn(me_conn, "결혼 준비 앱 만들어 줘", fp)
    r = turn["reply"]
    assert r["build"] is None and r["build_error"] is None and r["build_plan"] is None
    assert r["build_questions"] == {"request": "결혼 준비 앱", "questions": questions[:2], "round": 1, "rounds": 3}
    assert len(fp.calls) == 2  # no screen call before the answers
    run_turn(me_conn, "결혼 준비 앱\n- 무엇을 같이 챙길까요? 일정·할 일", fp)
    assert "되물어도 되는가: 예 · 이번이 2번째" in fp.calls[3]["prompt"]
    run_turn(me_conn, "결혼 준비 앱\n- 결혼식 날짜가 정해졌어요? 5월", fp)
    turn = run_turn(me_conn, "결혼 준비 앱\n- 예산은? 넘김", fp, through_plan=False)
    assert "되물어도 되는가: 아니오" in fp.calls[7]["prompt"]  # three rounds asked: no more
    r = turn["reply"]
    assert r["build_questions"] is None and r["build"] is None and r["build_plan"]["spec"]["name"] == "결혼 준비"
    assert [c["task"] for c in fp.calls].count("build_screen") == 0  # nothing made before 만들기
    made = chat_repo.create_chat_turn(me_conn, chat.PLAN_CONFIRM, plan_turn=turn["id"])
    assert chat.process_next(fp) is True
    assert fp.calls[-1]["task"] == "build_screen" and fp.calls[-2]["task"] == "build"  # no chat call
    assert chat_repo.get_chat_turn(me_conn, made)["reply"]["build"]["screen"] == SCREEN


def test_this_as_it_is_skips_the_questions(me_conn):
    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비 앱"}), "build": plan(),
                       "build_screen": {"html": SCREEN}})
    run_turn(me_conn, "결혼 준비 앱. 이대로 만들어 줘", fp, through_plan=False)
    assert "되물어도 되는가: 아니오" in fp.calls[1]["prompt"]


def test_a_request_after_a_plan_changes_the_plan_without_asking(me_conn):
    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비 앱"}), "build": plan(),
                       "build_screen": {"html": SCREEN}})
    run_turn(me_conn, "결혼 준비 앱", fp, through_plan=False)
    run_turn(me_conn, "결혼 준비 기획서에서 이렇게 바꿔줘: 예산 칸도", fp, through_plan=False)
    assert "되물어도 되는가: 예" in fp.calls[1]["prompt"] and "되물어도 되는가: 아니오" in fp.calls[3]["prompt"]


def test_a_screen_that_breaks_a_rule_is_written_again_once(me_conn):
    bad = SCREEN + "<script>alert('저장했어요')</script>"
    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비"}),
                       "build": plan(), "build_screen": [{"html": bad}, {"html": SCREEN}]})
    turn = run_turn(me_conn, "결혼 준비 앱", fp)
    assert turn["reply"]["build"]["screen"] == SCREEN
    assert "alert()는 쓸 수 없어요" in fp.calls[3]["prompt"]  # the second call is told what to fix
    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비"}),
                       "build": plan(), "build_screen": {"html": bad}})
    b = run_turn(me_conn, "결혼 준비 앱 하나 더", fp)["reply"]["build"]
    assert b["screen"] is None and "alert()" in b["screen_error"] and len(fp.calls) == 4
    out = chat.apply_turn(me_conn, chat_repo.list_chat_turns(me_conn)[0]["id"], field_keys=[], question_ids=[],
                          record_indexes=[], build=True)
    assert app_repo.get_app(me_conn, out["app_id"])["screen_html"] is None  # the basic screen shows it


def test_a_failed_screen_call_still_offers_the_spec(me_conn):
    from life.core.llm.provider import LLMError

    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비"}),
                       "build": plan(), "build_screen": LLMError("down")})
    b = run_turn(me_conn, "결혼 준비 앱", fp)["reply"]["build"]
    assert b["screen"] is None and b["screen_error"] == "화면 코드를 받지 못했어요."


def test_changing_an_app_keeps_its_records_and_can_be_undone(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(ledger_spec()))  # an app from before collections
    app_repo.add_record(me_conn, app_id, {"day": "2026-12-01", "amount": 5000, "category": "식비"})
    new = {"name": "가계부", "icon": "💰", "description": "", "color": "amber",
           "collections": [{"key": "main", "label": "지출", "single": False, "fields": [
               f("day", "날짜", "date", required=True), f("amount", "금액", "money", required=True),
               f("memo", "메모", "text")]}],
           "links": [], "keywords": []}
    fp = FakeProvider({"chat": answer(build={"app_id": app_id, "request": "화면 만들고 메모 칸 추가, 분류는 빼"}),
                       "build": plan(spec=new, seed=[]), "build_screen": {"html": SCREEN}})
    turn = run_turn(me_conn, "가계부 화면 만들어 줘. 메모 칸 넣고 분류는 빼", fp)
    assert "되물어도 되는가: 아니오" in fp.calls[1]["prompt"]  # never asks before a change
    assert '"name": "가계부"' in fp.calls[1]["prompt"]  # the current spec is given
    assert '"category": "식비"' in fp.calls[2]["prompt"]  # the screen call sees the app's records
    assert turn["reply"]["build"]["dropped"] == ["기록의 분류"]
    chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=True)
    app = app_repo.get_app(me_conn, app_id)
    assert app["screen_html"] == SCREEN and app["spec"]["collections"][0]["label"] == "지출"
    assert app_repo.list_records(me_conn, app_id)[0]["values"]["category"] == "식비"  # kept, only hidden
    assert app_repo.undo_app_spec(me_conn, app_id) is True
    back = app_repo.get_app(me_conn, app_id)
    assert back["screen_html"] is None and back["spec"]["collections"][0]["label"] == "기록"
    assert app_repo.undo_app_spec(me_conn, app_id) is True  # undo of the undo: the new pair again
    assert app_repo.get_app(me_conn, app_id)["screen_html"] == SCREEN


def test_a_bad_spec_or_a_failed_build_keeps_the_rest_of_the_turn(me_conn):
    broken = {**wedding_spec(), "keywords": []}
    broken["collections"][1]["fields"][2]["options"] = []
    fp = FakeProvider({
        "chat": [answer(reply="만들어 볼게요.", build={"app_id": None, "request": "가계부"},
                        values=[value("region_sido", "경기도", "경기도에 살아")]),
                 answer(build={"app_id": 404, "request": "없는 앱 고치기"})],
        "build": plan(spec=broken),
    })
    turn = run_turn(me_conn, "경기도에 살아. 가계부 만들어 줘", fp)
    assert turn["reply"]["build"] is None and "선택지가" in turn["reply"]["build_error"]
    assert [v["field"] for v in turn["reply"]["values"]] == ["region_sido"]
    assert len(fp.calls) == 2  # no screen call for a spec that does not pass
    turn = run_turn(me_conn, "그 앱 고쳐 줘", fp)
    assert turn["reply"]["build_error"] == "고칠 앱을 찾지 못했어요."
    assert len(fp.calls) == 3  # no build call for an app that does not exist


def test_build_progress_is_shown_while_it_runs(me_conn):
    seen = []

    def screen(prompt, files):
        seen.append(chat_repo.list_chat_turns(me_conn)[0]["progress"])
        return {"html": SCREEN}

    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비"}), "build": plan(),
                       "build_screen": screen})
    run_turn(me_conn, "결혼 준비 앱", fp)
    assert seen == [chat.PROGRESS_SCREEN]


def test_a_failed_call_marks_the_turn_as_an_error(me_conn):
    turn = run_turn(me_conn, "안녕", FakeProvider({}))
    assert turn["status"] == "error" and "답을 만들지 못했어요" in turn["error"]
    assert chat.process_next(FakeProvider({})) is False  # nothing left in the queue


# --- records changed and removed by words ----------------------------------------------------------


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
    assert [(c["task"], c["tier"]) for c in fp.calls] == [("chat", "mid"), ("finish", "mid")]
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


# --- 멈추기, 지금 보내기, the build's progress, its push, 만들기 취소 ------------------------------------


def test_a_waiting_turn_can_be_stopped_before_it_starts(me_conn):
    turn_id = chat_repo.create_chat_turn(me_conn, "안녕")
    assert chat.stop_turn(me_conn, turn_id) is True
    assert chat.process_next(FakeProvider({"chat": answer()})) is False  # nothing left to answer
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    assert turn["status"] == "error" and turn["stopped_at"] and turn["error"] is None
    assert chat.stop_turn(me_conn, turn_id) is False  # finished: nothing to stop


def test_stopping_a_running_build_cuts_off_its_calls_and_keeps_the_stop(me_conn, monkeypatch):
    sent = []
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: sent.append(payload))
    fp = FakeProvider({"chat": answer(build={"app_id": None, "request": "결혼 준비"}), "build": plan()})
    planned = run_turn(me_conn, "결혼 준비 앱", fp, through_plan=False)
    assert sent[0]["title"] == "기획서가 준비됐어요"
    sent.clear()
    turn_id = chat_repo.create_chat_turn(me_conn, chat.PLAN_CONFIRM, plan_turn=planned["id"])

    def screen(prompt, files):
        assert chat.stop_turn(me_conn, turn_id) is True  # the member presses 멈추기 mid-call
        return {"html": "<main>no script</main>"}  # breaks a rule: a second call would follow

    fp.responses["build_screen"] = screen
    assert chat.process_next(fp) is True
    assert [c["task"] for c in fp.calls] == ["chat", "build", "build_screen"]  # no second screen call
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    assert turn["status"] == "error" and turn["stopped_at"] and turn["reply"] is None
    assert sent == [] and chat._running == {}


def test_a_turn_waits_for_the_members_earlier_turn_unless_sent_now(me_conn):
    first = chat_repo.create_chat_turn(me_conn, "가계부 앱 만들어 줘")
    assert chat_repo.claim_next_chat_turn(me_conn)["id"] == first
    after = chat_repo.create_chat_turn(me_conn, "병원비 칸도 넣어 줘")
    now = chat_repo.create_chat_turn(me_conn, "오늘 날씨 어때?", skip_wait=True)
    assert chat_repo.get_chat_turn(me_conn, now)["skip_wait"] is True
    assert chat_repo.claim_next_chat_turn(me_conn)["id"] == now  # answered alongside the build
    assert chat_repo.claim_next_chat_turn(me_conn) is None  # 'after' waits for the build
    chat_repo.finish_chat_turn(me_conn, first, reply={"reply": "만들었어요."})
    chat_repo.finish_chat_turn(me_conn, now, reply={"reply": "맑아요."})
    assert chat_repo.claim_next_chat_turn(me_conn)["id"] == after


def test_a_finished_build_is_pushed_and_other_turns_are_not(me_conn, monkeypatch):
    sent = []
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: sent.append(payload))
    run_turn(me_conn, "안녕", FakeProvider({"chat": answer()}))
    assert sent == []
    turn = run_turn(me_conn, "결혼 준비 앱", FakeProvider({
        "chat": answer(build={"app_id": None, "request": "결혼 준비"}), "build": plan(),
        "build_screen": {"html": SCREEN}}))
    assert sent[0]["title"] == "기획서가 준비됐어요" and sent[0]["url"] == f"/chat#turn-{turn['plan_turn']}"
    assert sent[1:] == [{"title": "새 앱 미리보기가 준비됐어요",
                     "body": "💍 결혼 준비: 눌러 보고 '이대로 만들기'를 누르면 앱이 생겨요.",
                     "url": f"/chat#turn-{turn['id']}", "tag": f"build-{turn['id']}", "quiet_on": "/chat"}]
    sent.clear()
    run_turn(me_conn, "앱 만들어 줘", FakeProvider({"chat": answer(build={"app_id": None, "request": "x"}),
                                                  "build": plan(spec={"name": ""})}))
    assert sent[0]["title"] == "앱을 만들지 못했어요"


def test_build_stage_creeps_through_the_steps():
    from datetime import datetime, timezone

    now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
    turn = {"status": "running", "progress": chat.PROGRESS_SCREEN, "progress_at": "2026-12-09T11:57:30Z",
            "created_at": "2026-12-09T11:56:40Z"}
    st = chat.build_stage(turn, now)
    assert st["step"] == 2 and st["steps"] == ["설계", "코드·시험", "화면 짜기"] and st["elapsed_text"] == "3분 20초째"
    assert 75 < st["percent"] < 76  # 50 + 40 * (1 - e^-1)
    plan_st = chat.build_stage({**turn, "progress": chat.PROGRESS_PLAN, "progress_at": "2026-12-09T12:00:00Z"}, now)
    assert plan_st["step"] == 0 and plan_st["percent"] == 3
    assert chat.build_stage({**turn, "progress": None}, now) is None  # not building (yet)
    assert chat.build_stage({**turn, "status": "done"}, now) is None


def test_discarding_a_build_drops_it_and_keeps_the_rest(me_conn):
    turn = run_turn(me_conn, "결혼 준비 앱. 나 92년생이야", FakeProvider({
        "chat": answer(build={"app_id": None, "request": "결혼 준비"},
                       values=[value("birth_year", 1992, "나 92년생이야")]),
        "build": plan(), "build_screen": {"html": SCREEN}}))
    dropped = chat.discard_build(me_conn, turn["id"])
    assert dropped == {"name": "결혼 준비", "icon": "💍", "app_id": None}
    reply = chat_repo.get_chat_turn(me_conn, turn["id"])["reply"]
    assert reply["build"] is None and reply["build_discarded"] == dropped
    assert chat_repo.get_chat_turn(me_conn, turn["plan_turn"])["reply"]["values"]  # the plan turn keeps its values
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=True)
    assert out["app_id"] is None and app_repo.list_apps(me_conn) == []
    with pytest.raises(chat.ChatStateError):
        chat.discard_build(me_conn, turn["id"])
    with pytest.raises(KeyError):
        chat.discard_build(me_conn, 999)


def test_an_app_with_jobs_gets_its_code_written_test_run_and_fixed(me_conn):
    from life.tools.appkit import code as app_code

    from tests.tools.appkit.test_code import CODE, watch_spec

    spec = watch_spec(accounts=[])
    raw = {**spec, "collections": [{"fed_by": "", **c} for c in spec["collections"]], "accounts": []}
    broken = "def check(ctx):\n    raise ValueError('선택자를 못 찾음')\n\ndef count(ctx, args):\n    return {}\n"
    fp = FakeProvider({
        "chat": answer(build={"app_id": None, "request": "캠핑장 빈자리 알림"}),
        "build": plan(spec=raw, seed=[{"collection": "dates", "values_json": '{"day": "2026-12-24"}'}],
                      code_brief="dates의 날짜마다 빈자리를 보고 found에 넣고 알림."),
        "build_code": [{"code": "def check(ctx:\n", "notes": ""}, {"code": broken, "notes": ""},
                       {"code": CODE, "notes": ""}],
        "build_screen": {"html": SCREEN},
    })
    turn = run_turn(me_conn, "캠핑장 빈자리 나면 알려 주는 앱", fp)
    tasks = [(c["task"], c["tier"]) for c in fp.calls]
    assert tasks.count(("build_code", "mid")) == 3 and tasks[-1] == ("build_screen", "smart")
    code_calls = [c for c in fp.calls if c["task"] == "build_code"]
    assert "파이썬 문법 오류" in code_calls[1]["prompt"] and "선택자를 못 찾음" in code_calls[2]["prompt"]
    assert "ctx.store" in code_calls[0]["prompt"]  # the toolkit guide goes with it
    b = turn["reply"]["build"]
    assert b["code"] == CODE and b["code_error"] is None
    assert [(t["key"], t["ok"]) for t in b["code_tests"]] == [("check", True), ("count", True)]
    assert b["code_tests"][0]["notifications"] == ["자리 났어요"] and b["code_tests"][0]["records"]["found"] == 1
    assert "count:" in fp.calls[-1]["prompt"]  # the screen hears what the code returns
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=True)
    assert app_code.read_code(out["app_id"]) == CODE


def test_code_that_never_passes_still_makes_the_app_with_a_warning(me_conn):
    from tests.tools.appkit.test_code import watch_spec

    spec = watch_spec(accounts=[], actions=[])
    raw = {**spec, "collections": [{"fed_by": "", **c} for c in spec["collections"]], "accounts": [], "actions": []}
    fp = FakeProvider({
        "chat": answer(build={"app_id": None, "request": "캠핑"}), "build": plan(spec=raw, seed=[]),
        "build_code": {"code": "def check(ctx):\n    raise ValueError('막힘')\n", "notes": ""},
        "build_screen": {"html": SCREEN}})
    turn = run_turn(me_conn, "캠핑 앱", fp)
    b = turn["reply"]["build"]
    assert "막힘" in b["code_error"] and b["screen"] == SCREEN
    assert "시험 실행에서 다 되지 않은 게" in turn["reply"]["reply"]
