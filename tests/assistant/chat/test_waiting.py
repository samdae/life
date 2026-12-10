"""What the chat takes from the apps without knowing them: the questions they wait to hear (from
their reports, answered through their actions), what an app tells of itself, the screens it can
open. docs/impl/41-assistant-chat.md"""

from __future__ import annotations

from life.apps.benefits.repo import member as benefit_repo
from life.assistant.chat import cards, material, waiting
from life.core import registry
from life.core.report import AppRef, Question, Report


def report(key: str, *questions: Question, **more) -> Report:
    return Report(app=AppRef(key=key, name=key), questions=list(questions), **more)


def test_the_open_questions_are_the_reports_and_a_taken_number_is_left_out():
    reports = [report("first", Question(7, "이사 계획이 있나요?", action="first.answer"),
                      Question(3, "월세는 얼마인가요?", "monthly_rent", "first.answer")),
               report("quiet"),
               report("second", Question(7, "다른 앱의 7번", action="second.answer"),
                      Question(9, "차가 있나요?", action="second.answer"))]
    got = waiting.of_reports(reports)
    assert [(q["id"], q["action"]) for q in got] == [(7, "first.answer"), (3, "first.answer"), (9, "second.answer")]
    assert got[0]["field_key"] is None and got[1]["field_key"] == "monthly_rent"  # "" means in words
    assert got[0]["text"] == "이사 계획이 있나요?"


def test_an_answer_goes_through_the_action_of_the_app_that_asked(me_conn):
    qid = benefit_repo.open_question(me_conn, text="올해 이사할 계획이 있나요?")
    with cards.ctx_of(me_conn) as ctx:
        asked = waiting.open_questions(ctx)
        assert [(q["id"], q["text"], q["action"]) for q in asked] == [(qid, "올해 이사할 계획이 있나요?", "benefit.answer")]
        assert waiting.answer(ctx, 999, "없는 질문") is False
        assert waiting.answer(ctx, qid, "내년 봄에 이사할 예정") is True
        row = benefit_repo.get_question(me_conn, qid)
        assert row["status"] != "open" and row["answer"] == "내년 봄에 이사할 예정"
        assert waiting.answer(ctx, qid, "다시 답함", asked) is False  # answered since: the app refuses
        assert waiting.open_questions(ctx) == []


def test_a_question_without_an_action_cannot_be_answered_from_the_chat(me_conn):
    with cards.ctx_of(me_conn) as ctx:
        assert waiting.answer(ctx, 5, "답", [{"id": 5, "text": "?", "field_key": None, "action": ""}]) is False


def test_what_an_app_tells_of_itself_fills_its_part_of_the_prompt():
    reports = [report("benefits"), report("stocks", context="- 2026-12-09 엔비디아(NVDA): [중립] 엇갈려요")]
    assert material.app_context(reports, "stocks") == "- 2026-12-09 엔비디아(NVDA): [중립] 엇갈려요"
    assert material.app_context(reports, "benefits") == "(없음)"  # it reports, with nothing to tell
    assert material.app_context([], "stocks") == "(없음)"  # its report failed or the app is not there


def test_the_screens_to_open_are_the_assistants_own_then_the_apps():
    targets = material.targets()
    own = [p.key for p in material.OWN_PAGES]
    assert own == ["briefing", "ask", "profile", "apps", "settings"]
    assert list(targets) == own + [p.key for p in registry.pages()]
    assert targets["wallet"] == ("/wallet", "내 혜택") and targets["stocks_ticker"] == ("/stocks/ticker", "티커 동향")
    text = material.targets_text()
    assert "- wallet: 정부 혜택 앱 · 쓰는 중인 혜택" in text and "- settings: 설정" in text
    assert "- stocks: 주식칼럼 앱" in text and text.count("\n") == len(targets) - 1
