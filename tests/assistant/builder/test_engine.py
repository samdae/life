"""App making with Claude Code (life.assistant.builder.engine, session): the turns run against a fake
driver (fake_drive.py) instead of a container; the chat's cards, life's own check and apply are real."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from life.assistant.builder import engine, session, stages
from life.assistant.chat import chat
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.tools.appkit import code as app_code
from life.tools.appkit import repo as app_repo

from tests.assistant.builder.helpers import SCREEN, wedding_spec
from tests.assistant.chat.helpers import answer, run_turn

FAKE = Path(__file__).with_name("fake_drive.py")
CODE = 'def check(ctx):\n    ctx.store("tasks", {"title": "새 일", "status": "예정"}, key=("title",))\n'


def spec_with_job() -> dict:
    return {**wedding_spec(), "jobs": [{"key": "check", "label": "확인", "every": "1d", "when": "", "weekdays": False,
                                        "timeout": 60}]}


def plan_text(spec: dict | None = None) -> str:
    block = json.dumps({"spec": spec or spec_with_job(), "features": ["할 일 체크", "매일 확인"], "shared": False},
                       ensure_ascii=False)
    return f"결혼 준비를 챙기는 앱이에요.\n\n```json\n{block}\n```"


@pytest.fixture
def driver(monkeypatch, tmp_path):
    """steps(list) -> the fake's script; .requests() gives what each run was sent."""
    script = tmp_path / "drive.json"
    monkeypatch.setenv("FAKE_DRIVE", str(script))
    monkeypatch.setattr(engine, "command", lambda name, draft, env_names: [sys.executable, str(FAKE)])
    monkeypatch.setattr(engine, "auth_env", lambda: {"ANTHROPIC_API_KEY": "test"})
    monkeypatch.setattr(engine, "use_engine", lambda: True)

    class Driver:
        def steps(self, steps):
            script.write_text(json.dumps(steps, ensure_ascii=False), encoding="utf-8")
            script.with_suffix(".n").unlink(missing_ok=True)

        def requests(self):
            log = script.with_suffix(".log")
            return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    return Driver()


def chat_says(request, app_id=None):
    return answer(reply="만들어 볼게요.", build={"app_id": app_id, "request": request})


def test_a_new_app_asks_then_plans_then_builds_with_life_checking_and_is_kept_with_its_session(me_conn, driver):
    ask = {"type": "ask", "questions": [
        {"question": "무엇을 챙길까요?", "header": "기능", "multiSelect": True,
         "options": [{"label": "할 일(기본)", "description": ""}, {"label": "예산", "description": ""}]},
        {"question": "결혼식은 언제예요?", "header": "날짜", "options": []}]}
    bad_screen = "<main></main><script>alert('x')</script>"
    driver.steps([
        {"events": [{"type": "progress", "kind": "web", "text": "웹: 예식장 사이트"}, ask]},
        {"events": [{"type": "say", "text": "계획이에요."}, {"type": "plan", "text": plan_text()}]},
        {"files": {"spec.json": json.dumps(spec_with_job(), ensure_ascii=False), "screen.html": bad_screen,
                   "app.py": CODE, "seed.json": json.dumps([{"collection": "tasks", "values": {"title": "상견례"}}])},
         "events": [{"type": "progress", "kind": "write", "text": "screen.html 쓰는 중"},
                    {"type": "say", "text": "다 만들었어요."}]},
        {"files": {"screen.html": SCREEN}, "events": [{"type": "say", "text": "화면을 고쳤어요. 확인 작업도 돌려 봤어요."}]},
    ])
    fp = FakeProvider({"chat": [chat_says("결혼 준비 앱"), chat_says("결혼 준비 앱")]})
    first = run_turn(me_conn, "결혼 준비 앱 만들어 줘", fp)
    bq = first["reply"]["build_questions"]
    assert bq["engine"] == "claude-code" and bq["session"] == "s1" and bq["round"] == 1
    assert bq["questions"] == [{"text": "무엇을 챙길까요?", "kind": "multi", "options": ["할 일(기본)", "예산"]},
                               {"text": "결혼식은 언제예요?", "kind": "text", "options": []}]
    req = driver.requests()[0]
    assert req["mode"] == "plan" and req["session"] is None and "새 앱 요청: 결혼 준비 앱" in req["prompt"]
    assert (engine.claude_dir() / "skills" / "life-app" / "SKILL.md").is_file()  # the guides are there
    assert (engine.claude_dir() / "CLAUDE.md").is_file()

    turn = run_turn(me_conn, "결혼 준비 앱\n- 무엇을 챙길까요? 할 일(기본)", fp)  # answers: same session, then 만들기
    reqs = driver.requests()
    assert reqs[1]["session"] == "s1" and reqs[1]["prompt"].startswith("결혼 준비 앱\n- 무엇을")
    assert reqs[2]["mode"] == "build" and reqs[2]["session"] == "s1" and reqs[2]["prompt"] == session.GO_BUILD
    assert "screen.html 화면 규칙" in reqs[3]["prompt"]  # life's check sent the broken rule back
    plan_turn = chat_repo.get_chat_turn(me_conn, turn["plan_turn"])["reply"]["build_plan"]
    assert plan_turn["spec"]["name"] == "결혼 준비" and plan_turn["features"] == ["할 일 체크", "매일 확인"]
    assert plan_turn["session"] == "s1" and plan_turn["engine"] == "claude-code"
    b = turn["reply"]["build"]
    assert b["screen"] == SCREEN and b["screen_error"] is None and b["code"] == CODE and b["code_error"] is None
    assert [t["ok"] for t in b["code_tests"]] == [True] and b["code_tests"][0]["records"] == {"tasks": 2}
    assert [s["values"]["title"] for s in b["seed"]] == ["상견례"]
    assert turn["reply"]["reply"] == "화면을 고쳤어요. 확인 작업도 돌려 봤어요."
    out = chat.apply_turn(me_conn, turn["id"], field_keys=[], question_ids=[], record_indexes=[], build=True)
    app = app_repo.get_app(me_conn, out["app_id"])
    assert app["screen_html"] == SCREEN and app_code.read_code(app["id"]) == CODE
    assert session.app_session(app["id"]) == "s1"


def test_a_change_resumes_the_apps_session_on_a_draft_of_its_files(me_conn, driver):
    app_id = app_repo.create_app(me_conn, wedding_spec(), SCREEN)
    session.remember(app_id, {"engine": session.ENGINE, "session": "made-it"})
    changed = {**wedding_spec(), "collections": wedding_spec()["collections"] + [
        {"key": "costs", "label": "지출", "single": False, "fields": [
            {"key": "amount", "label": "금액", "type": "money", "options": [], "required": False, "unit": "원"}]}]}
    driver.steps([{"files": {"spec.json": json.dumps(changed, ensure_ascii=False)},
                   "events": [{"type": "say", "text": "지출 묶음을 더했어요."}]}])
    fp = FakeProvider({"chat": chat_says("지출 칸 넣어줘", app_id)})
    turn = run_turn(me_conn, "결혼 준비 앱에 지출 넣어줘", fp)
    req = driver.requests()[0]
    assert req["mode"] == "build" and req["session"] == "made-it" and "고칠 앱: 결혼 준비" in req["prompt"]
    assert req["files"] == ["screen.html", "spec.json"]  # the draft starts as the app is
    b = turn["reply"]["build"]
    assert b["app_id"] == app_id and [c["key"] for c in b["spec"]["collections"]] == ["info", "tasks", "costs"]
    assert b["screen"] == SCREEN and b["dropped"] == []


def test_a_plan_without_its_json_block_is_asked_again_and_an_error_ends_the_turn(me_conn, driver):
    driver.steps([{"events": [{"type": "plan", "text": "이렇게 할게요(블록 없음)."}]},
                  {"events": [{"type": "plan", "text": plan_text()}]}])
    fp = FakeProvider({"chat": chat_says("결혼 준비 앱")})
    turn = run_turn(me_conn, "결혼 준비 앱 만들어 줘", fp, through_plan=False)
    assert "JSON 블록이 없어요" in driver.requests()[1]["prompt"]
    assert turn["reply"]["build_plan"]["spec"]["name"] == "결혼 준비"
    driver.steps([{"error": "Not logged in · Please run /login", "events": []}])
    fp = FakeProvider({"chat": chat_says("가계부 앱")})
    turn = run_turn(me_conn, "가계부 앱 만들어 줘", fp)
    r = turn["reply"]
    assert r["build_error"] == "앱 계획을 세우지 못했어요: Not logged in · Please run /login"
    assert r["build_plan"] is None and r["build_questions"] is None


def test_the_bar_follows_the_stage_and_not_the_words_after_it(me_conn):
    turn_id = chat_repo.create_chat_turn(me_conn, "앱")
    chat_repo.set_chat_progress(me_conn, turn_id, stages.PROGRESS_AGENT_BUILD)
    at = chat_repo.get_chat_turn(me_conn, turn_id)["progress_at"]
    me_conn.execute("UPDATE chat_turns SET progress_at='2026-01-01T00:00:00Z' WHERE id=?", (turn_id,))
    chat_repo.set_chat_progress(me_conn, turn_id, stages.PROGRESS_AGENT_BUILD + stages.DETAIL + "app.py 쓰는 중")
    row = chat_repo.get_chat_turn(me_conn, turn_id)
    assert row["progress_at"] == "2026-01-01T00:00:00Z" and at
    st = stages.build_stage({**row, "status": "running"})
    assert st["step"] == 1 and st["steps"] == ["설계", "만들기", "시험"]
    chat_repo.set_chat_progress(me_conn, turn_id, stages.PROGRESS_AGENT_CHECK)
    assert chat_repo.get_chat_turn(me_conn, turn_id)["progress_at"] != "2026-01-01T00:00:00Z"


def test_the_engine_is_used_only_with_a_sign_in(monkeypatch, life_home):
    monkeypatch.setattr(engine, "auth_env", lambda: {})
    assert engine.why_not().startswith("Claude Code 로그인이 없어요") and engine.use_engine() is False
