"""The builder (life.assistant.builder) on its own: questions, the 기획서, the app's code and screen,
the progress it reports. (Through the chat: tests/assistant/chat/test_chat_build.py.)"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path

import life.assistant.builder as builder_package
from life.assistant.builder import make, plan, stages
from life.assistant.builder import code as build_code
from life.core.llm.fake import FakeProvider
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

from tests.assistant.builder.helpers import SCREEN, ledger_spec, wedding_spec
from tests.assistant.builder.helpers import plan as design
from tests.tools.appkit.test_code import CODE, watch_spec


def test_the_builder_does_not_know_the_chat_or_any_app():
    folder = Path(builder_package.__file__).resolve().parent
    files = sorted(folder.glob("*.py"))
    assert len(files) >= 6
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            for name in names:
                assert not name.startswith(("life.assistant.chat", "life.apps")), f"{path.name} imports {name}"


def test_questions_are_cleaned():
    raw = [{"text": "무엇을 챙길까요?", "kind": "multi", "options": ["일정", "예산", "일정", " "]},
           {"text": "날짜는요?", "kind": "text", "options": ["안 쓰임"]},
           {"text": "고를 게 하나뿐", "kind": "single", "options": ["하나"]},
           {"text": "모르는 꼴", "kind": "range", "options": ["가", "나"]},
           {"text": "가" * 101, "kind": "text", "options": []}, "글만", None]
    assert plan.clean_questions(raw) == [
        {"text": "무엇을 챙길까요?", "kind": "multi", "options": ["일정", "예산"]},
        {"text": "날짜는요?", "kind": "text", "options": []}]
    many = [{"text": f"질문 {n}", "kind": "text", "options": []} for n in range(9)]
    assert len(plan.clean_questions(many)) == plan.MAX_QUESTIONS
    assert plan.clean_questions(None) == [] and plan.clean_questions("질문") == []


def test_a_new_app_is_asked_about_for_a_few_rounds_only():
    asked = {"build_questions": {"questions": []}}
    assert plan.rounds_asked([]) == (0, False)
    assert plan.rounds_asked([{"reply": "안녕"}, asked, asked]) == (2, False)
    assert plan.rounds_asked([asked, {"build_plan": {"spec": {}}}]) == (0, True)
    assert plan.rounds_asked([{"build": {"spec": {}}}, asked]) == (1, False)
    assert plan.rounds_asked([asked, None, asked]) == (1, False)  # a turn in between ends the run
    assert plan.may_ask(None, [], "결혼 준비 앱") == (True, 1)
    assert plan.may_ask(None, [asked, asked], "답") == (True, 3)
    assert plan.may_ask(None, [asked, asked, asked], "답") == (False, 4)  # MAX_ROUNDS asked
    assert plan.may_ask(None, [], "결혼 준비 앱. 이대로 만들어 줘요") == (False, 1)
    assert plan.may_ask(None, [{"build_plan": {"spec": {}}}], "예산 칸도 넣어 줘") == (False, 1)
    assert plan.may_ask({"id": 3}, [], "메모 칸 넣어 줘") == (False, 1)  # a change is never asked about


def test_a_new_app_gets_questions_and_then_its_plan(me_conn):
    questions = [{"text": "무엇을 챙길까요?", "kind": "multi", "options": ["일정", "예산"]}]
    fp = FakeProvider({"build": [design(reply="몇 가지만 정할게요.", spec=None, questions=questions), design()]})
    seen = []
    out = make.for_request(me_conn, "결혼 준비 앱", None, "없음", True, fp, round_no=2, progress=seen.append)
    assert out == {"build": None, "plan": None, "error": None, "reply": "몇 가지만 정할게요.",
                   "questions": {"request": "결혼 준비 앱", "questions": questions, "round": 2, "rounds": 3}}
    assert "되물어도 되는가: 예 · 이번이 2번째" in fp.calls[0]["prompt"] and "가족 1명" in fp.calls[0]["prompt"]
    out = make.for_request(me_conn, "결혼 준비 앱", None, "없음", False, fp, progress=seen.append)
    card = out["plan"]
    assert out["build"] is None and out["questions"] is None and out["reply"] == "결혼 준비 앱을 만들었어요."
    assert card["request"] == "결혼 준비 앱" and card["features"] == ["할 일 체크", "D-day"]
    assert card["spec"]["name"] == "결혼 준비" and card["summary"][0].startswith("기본 정보 (한 건)")
    assert [s["collection"] for s in card["seed"]] == ["tasks", "info"] and card["shared"] is False
    assert [c["task"] for c in fp.calls] == ["build", "build"]  # a new app stops at its plan: no screen yet
    assert seen == [stages.PROGRESS_PLAN, stages.PROGRESS_PLAN]
    assert app_repo.list_apps(me_conn) == []  # nothing is stored by the builder


def test_a_spec_that_does_not_pass_is_an_error(me_conn):
    broken = {**wedding_spec(), "keywords": []}
    broken["collections"][1]["fields"][2]["options"] = []  # a choice with nothing to choose
    fp = FakeProvider({"build": design(spec=broken)})
    out = make.for_request(me_conn, "앱", None, "없음", False, fp)
    assert out["plan"] is None and out["build"] is None and "선택지가" in out["error"]
    assert len(fp.calls) == 1  # no screen call for a spec that does not pass


def test_a_plan_is_made_into_code_and_a_screen(me_conn):
    spec = watch_spec(accounts=[])
    broken = "def check(ctx):\n    raise ValueError('선택자를 못 찾음')\n\ndef count(ctx, args):\n    return {}\n"
    fp = FakeProvider({"build_code": [{"code": "def check(ctx:\n", "notes": ""}, {"code": broken, "notes": ""},
                                      {"code": CODE, "notes": ""}],
                       "build_screen": [{"html": "<main>no script</main>"}, {"html": SCREEN}]})
    card = {"request": "캠핑장 빈자리 알림", "spec": spec, "seed": [{"collection": "dates", "values": {"day": "2026-12-24"}}],
            "brief": "찾은 자리를 크게.", "code_brief": "날짜마다 빈자리를 본다.", "shared": True}
    seen = []
    out = make.from_plan(me_conn, card, "사용자: 캠핑", fp, progress=seen.append)
    assert out["reply"] == make.MADE_FROM_PLAN
    b = out["build"]
    assert b["app_id"] is None and b["code"] == CODE and b["code_error"] is None and b["screen"] == SCREEN
    assert b["screen_error"] is None and b["shared"] is True and b["dropped"] == []
    assert [(t["key"], t["ok"]) for t in b["code_tests"]] == [("check", True), ("count", True)]
    assert seen == [stages.PROGRESS_CODE, stages.PROGRESS_CODE_FIX, stages.PROGRESS_CODE_FIX,
                    stages.PROGRESS_SCREEN, stages.PROGRESS_FIX]
    code_calls = [c for c in fp.calls if c["task"] == "build_code"]
    assert "파이썬 문법 오류" in code_calls[1]["prompt"] and "선택자를 못 찾음" in code_calls[2]["prompt"]
    assert "ctx.store" in code_calls[0]["prompt"] and "날짜마다 빈자리를 본다." in code_calls[0]["prompt"]
    screen_calls = [c for c in fp.calls if c["task"] == "build_screen"]
    assert "count:" in screen_calls[0]["prompt"] and "찾은 자리를 크게." in screen_calls[0]["prompt"]
    assert "life.* 함수로 자료를 읽고 쓰지 않아요" not in screen_calls[0]["prompt"]
    assert "life.* 함수로 자료를 읽고 쓰지 않아요" in screen_calls[1]["prompt"]  # told the rule the first one broke


def test_code_that_never_passes_is_kept_with_what_failed(me_conn):
    spec = watch_spec(accounts=[], actions=[])
    fp = FakeProvider({"build_code": {"code": "def check(ctx):\n    raise ValueError('막힘')\n", "notes": ""}})
    seen = []
    done = build_code.write(me_conn, "캠핑", spec, "", [], None, "없음", fp, progress=seen.append)
    assert done["tries"] == build_code.CODE_TRIES == len(fp.calls) and "막힘" in done["error"]
    assert done["code"].startswith("def check") and [t["ok"] for t in done["tests"]] == [False]
    assert seen == [stages.PROGRESS_CODE_FIX] * build_code.CODE_TRIES
    card = {"request": "캠핑", "spec": spec}
    fp = FakeProvider({"build_code": {"code": "def check(ctx):\n    raise ValueError('막힘')\n", "notes": ""},
                       "build_screen": {"html": SCREEN}})
    out = make.from_plan(me_conn, card, "없음", fp)
    assert out["reply"] == make.MADE_FROM_PLAN + make.MADE_WITH_FAILED_TESTS and out["build"]["screen"] == SCREEN


def test_a_change_is_designed_and_made_in_one_go(me_conn):
    app_id = app_repo.create_app(me_conn, validate_spec(ledger_spec()))
    app_repo.add_record(me_conn, app_id, {"day": "2026-12-01", "amount": 5000, "category": "식비"})
    app = app_repo.get_app(me_conn, app_id)
    new = {**wedding_spec(), "name": "가계부", "keywords": []}
    fp = FakeProvider({"build": design(spec=new, seed=[], shared=True), "build_screen": {"html": SCREEN}})
    seen = []
    out = make.for_request(me_conn, "할 일로 바꿔 줘", app, "없음", False, fp, progress=seen.append)
    b = out["build"]
    assert out["plan"] is None and b["app_id"] == app_id and b["screen"] == SCREEN
    assert b["dropped"] == ["기록"] and b["shared"] is False  # a change does not share an app
    assert '"category": "식비"' in fp.calls[1]["prompt"]  # the screen call sees the app's records
    assert seen == [stages.PROGRESS_PLAN, stages.PROGRESS_SCREEN]
    assert app_repo.get_app(me_conn, app_id)["spec"]["name"] == "가계부"  # the app itself is untouched


def test_build_stage_creeps_through_the_steps():
    now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
    turn = {"status": "running", "progress": stages.PROGRESS_SCREEN, "progress_at": "2026-12-09T11:57:30Z",
            "created_at": "2026-12-09T11:56:40Z"}
    st = stages.build_stage(turn, now)
    assert st["step"] == 2 and st["steps"] == ["설계", "코드·시험", "화면 짜기"] and st["elapsed_text"] == "3분 20초째"
    assert 75 < st["percent"] < 76  # 50 + 40 * (1 - e^-1)
    plan_st = stages.build_stage({**turn, "progress": stages.PROGRESS_PLAN, "progress_at": "2026-12-09T12:00:00Z"}, now)
    assert plan_st["step"] == 0 and plan_st["percent"] == 3
    assert stages.build_stage({**turn, "progress": None}, now) is None  # not building (yet)
    assert stages.build_stage({**turn, "status": "done"}, now) is None
    assert stages.elapsed_text(45) == "45초째" and stages.elapsed_text(-3) == "0초째"


def test_the_words_of_the_push_when_a_build_is_done():
    spec = {"name": "결혼 준비", "icon": "💍"}
    assert stages.done_words(None, None, None) is None
    assert stages.done_words(None, {"spec": spec}, None)[0] == "기획서가 준비됐어요"
    assert stages.done_words({"spec": spec, "app_id": None, "screen": SCREEN}, None, None) == (
        "새 앱 미리보기가 준비됐어요", "💍 결혼 준비: 눌러 보고 '이대로 만들기'를 누르면 앱이 생겨요.")
    title, body = stages.done_words({"spec": spec, "app_id": 4, "screen": SCREEN}, None, None)
    assert title == "고친 앱 미리보기가 준비됐어요" and "'이대로 고치기'" in body
    assert "화면은 못 짰지만" in stages.done_words({"spec": spec, "app_id": None, "screen": None}, None, None)[1]
    assert "시험 실행에서 안 된 게" in stages.done_words(
        {"spec": spec, "app_id": None, "screen": SCREEN, "code_error": "막힘"}, None, None)[1]
    title, body = stages.done_words(None, None, "선택지가 없어요. " * 20)
    assert title == "앱을 만들지 못했어요" and len(body) <= 80
