"""The chat's worker: 멈추기, 지금 보내기, the push when a build is done."""

from __future__ import annotations

from life.assistant.chat import chat
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider

from tests.assistant.builder.helpers import SCREEN, plan
from tests.assistant.chat.helpers import answer, run_turn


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
