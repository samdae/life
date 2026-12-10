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


def test_what_the_apps_tell_of_themselves_stands_under_their_names():
    reports = [report("혜택", context="지금 있는 혜택이다.\n- [혜택 3] 월세 공제"), report("조용한 앱"),
               report("주식", context="- [동향 7] 엔비디아(NVDA): [중립] 엇갈려요")]
    assert material.app_notes(reports) == ("### 혜택\n지금 있는 혜택이다.\n- [혜택 3] 월세 공제\n\n"
                                          "### 주식\n- [동향 7] 엔비디아(NVDA): [중립] 엇갈려요")
    assert material.app_notes([report("조용한 앱")]) == "없음"  # nothing to tell
    assert material.app_notes([]) == "없음"  # every report failed, or there is no app


def test_what_is_coming_is_listed_with_the_key_and_date_its_action_takes(me_conn):
    from datetime import timedelta

    from life.assistant.briefing import actions as briefing_actions  # noqa: F401 - registers coming.seen
    from life.core import actions
    from life.core.report import Coming

    with cards.ctx_of(me_conn) as ctx:
        day = lambda n: (ctx.today + timedelta(days=n)).isoformat()  # noqa: E731
        reports = [Report(app=AppRef(key="benefits", name="정부 혜택", icon="🏛️"),
                          coming=[Coming(key="i5-due", date=day(3), title="월세 공제 신청", url="/items/5",
                                         source="정부 혜택 · 신청 기한"),
                                  Coming(key="i9-end", date=day(0), title="K-패스", url="/items/9")]),
                   Report(app=AppRef(key="quiet", name="조용한 앱"))]
        assert material.coming_text(ctx, reports) == (f"- [i9-end | {day(0)}] 오늘 K-패스 · 정부 혜택\n"
                                                      f"- [i5-due | {day(3)}] D-3 월세 공제 신청 · 정부 혜택 · 신청 기한")
        actions.run(ctx, "coming.seen", {"key": "i5-due", "date": day(3)}, source="chat")  # as the line gives them
        assert material.coming_text(ctx, reports).split("\n")[1].endswith("신청 기한 (숨김)")
        assert material.coming_text(ctx, []) == "없음"


def test_the_screens_to_open_are_the_assistants_own_then_the_apps():
    targets = material.targets()
    own = [p.key for p in material.OWN_PAGES]
    assert own == ["briefing", "ask", "profile", "apps", "settings", "browse"]
    assert list(targets) == own + [p.key for p in registry.pages()]
    assert targets["wallet"] == ("/wallet", "내 혜택") and targets["stocks_ticker"] == ("/stocks/ticker", "티커 동향")
    text = material.targets_text()
    assert "- wallet: 정부 혜택 앱 · 쓰는 중인 혜택" in text and "- settings: 설정" in text
    assert "- stocks: 주식칼럼 앱" in text and text.count("\n") == len(targets) - 1
