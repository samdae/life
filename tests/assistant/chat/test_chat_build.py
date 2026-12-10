"""The home chat asking the builder (life.assistant.builder) for an app: questions, the 기획서, the
preview kept on the turn, and the app made only when applied."""

from __future__ import annotations

import pytest

from life.assistant.chat import chat
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

from tests.assistant.builder.helpers import SCREEN, f, ledger_spec, plan, wedding_spec
from tests.assistant.chat.helpers import answer, run_turn, value


def test_build_plans_then_writes_the_screen_and_makes_the_app_only_when_applied(me_conn):
    fp = FakeProvider({
        "chat": answer(reply="만들어 볼게요.", build={"app_id": None, "request": "결혼 준비 일정과 할 일"}),
        "build": plan(),
        "build_screen": {"html": SCREEN},
    })
    turn = run_turn(me_conn, "결혼 준비 앱 만들어 줘. 할 일 위주로", fp)
    reply = turn["reply"]
    assert [(c["task"], c["tier"]) for c in fp.calls] == [("chat", "normal"), ("build", "high"), ("build_screen", "high")]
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
    assert tasks.count(("build_code", "normal")) == 3 and tasks[-1] == ("build_screen", "high")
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
