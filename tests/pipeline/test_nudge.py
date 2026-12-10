"""먼저 말 거는 비서 (life/assistant/suggest/nudge.py)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from life.core import config
from life.tools.appkit.spec import validate_spec
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError
from life.assistant.suggest import nudge


def now_at(hour, minute=0, days=0):
    return (datetime.now(config.TZ) + timedelta(days=days)).replace(hour=hour, minute=minute, second=0,
                                                                     microsecond=0)


def spec(name="가계부"):
    return validate_spec({
        "name": name, "icon": "💰", "description": "", "color": "green",
        "collections": [{"key": "main", "label": "기록", "single": False, "fields": [
            {"key": "title", "label": "내용", "type": "text", "options": [], "required": True, "unit": ""}]}],
        "links": [],
    })


@pytest.fixture
def pushed(monkeypatch):
    out = []
    monkeypatch.setattr(nudge, "_push", lambda conn, nudge_id, intro, items: out.append((nudge_id, intro, items)))
    return out


def past_intro(conn, days_ago=3, answered=True):
    day = (config.today_local() - timedelta(days=days_ago)).isoformat()
    conn.execute("INSERT INTO nudges (day, kind, intro, created_at, answered_at) VALUES (?, 'intro', '안녕', ?, ?)",
                 (day, config.now_iso(), config.now_iso() if answered else None))
    conn.commit()


def shared_app_by_another(name="장보기 같이"):
    family = db_conn.connect_family()
    try:
        other = family_repo.add_member(family, "엄마")
    finally:
        family.close()
    conn = db_conn.connect_member(other)
    try:
        return app_repo.create_app(conn, spec(name), shared=True)
    finally:
        conn.close()


def test_the_first_message_asks_first_and_only_once_a_day(me_conn, pushed):
    assert nudge.run(me_conn, now_at(7)) == {"skipped": "not_due"}  # before 8
    done = nudge.run(me_conn, now_at(9))
    assert done["sent"] == "intro"
    n = nudge.get_nudge(me_conn, done["id"])
    assert n["kind"] == "intro" and "먼저 찾아와서" in n["intro"] and n["items"] == []
    assert len(pushed) == 1
    assert nudge.run(me_conn, now_at(15)) == {"skipped": "not_due"}


def test_quiet_hours_and_off_send_nothing(me_conn, pushed):
    assert nudge.due(me_conn, now_at(21, 30)) is None
    nudge.set_prefs(me_conn, level="off")
    assert nudge.due(me_conn, now_at(10)) is None
    assert nudge.run(me_conn, now_at(10), force=True) == {"skipped": "not_due"}
    assert pushed == []


def test_a_bundle_picks_from_the_candidates_and_the_ideas_with_real_quotes(me_conn, pushed):
    past_intro(me_conn)
    app_id = shared_app_by_another()
    chat_repo.create_chat_turn(me_conn, "장보기 목록에 우유 넣어줘")
    chat_repo.create_chat_turn(me_conn, "장보기 목록에 계란도 추가해줘")
    provider = FakeProvider({"nudge": {
        "interests": [{"topic": "장보기", "strength": 0.8, "quote": "장보기 목록에 우유"},
                      {"topic": "골프", "strength": 0.9, "quote": "골프 치러 가자"}],  # never said: dropped
        "ideas": [{"topic": "app:장보기", "title": "장보기 목록 앱 만들어 드릴까요?", "body": "자주 사는 걸 기억해요.",
                   "say": "장보기 목록 앱 만들어줘", "quote": "장보기 목록에 계란도", "score": 0.8},
                  {"topic": "app:골프", "title": "골프 앱?", "body": "", "say": "골프 앱", "quote": "골프 치러 가자",
                   "score": 0.9}],
        "picks": [{"ref": "c1", "title": "엄마가 앱을 만들었어요", "body": "같이 써 보세요.", "why": "", "score": 0.7},
                  {"ref": "i1", "title": "장보기 목록 앱 만들어 드릴까요?", "body": "자주 사는 걸 기억해요.",
                   "why": "장보기를 두 번 부탁하셔서", "score": 0.8},
                  {"ref": "i2", "title": "골프 앱?", "body": "", "why": "", "score": 0.9},
                  {"ref": "c9", "title": "없는 후보", "body": "", "why": "", "score": 1.0}],
        "intro": "민수님, 오늘 찾아온 게 있어요."}})
    done = nudge.run(me_conn, now_at(10), provider)
    assert done["sent"] == "bundle" and done["items"] == 2
    n = nudge.get_nudge(me_conn, done["id"])
    assert n["intro"] == "민수님, 오늘 찾아온 게 있어요."
    by_kind = {it["kind"]: it for it in n["items"]}
    assert by_kind["shared_app"]["url"] == f"/apps/{app_id}"
    assert by_kind["app_idea"]["say"] == "장보기 목록 앱 만들어줘" and by_kind["app_idea"]["topic"] == "app:장보기"
    assert [i["topic"] for i in nudge.interests(me_conn)] == ["장보기"]
    prompt = provider.calls[0]["prompt"]
    assert "장보기 목록에 우유 넣어줘" in prompt and "엄마님이" in prompt
    assert len(pushed) == 1


def test_the_codes_own_words_go_when_the_model_fails(me_conn, pushed):
    past_intro(me_conn)
    shared_app_by_another()
    done = nudge.run(me_conn, now_at(10), FakeProvider({"nudge": LLMError("down")}))
    assert done["sent"] == "bundle"
    assert nudge.get_nudge(me_conn, done["id"])["items"][0]["title"].startswith("엄마님이 만든")


def test_nothing_good_sends_nothing_but_the_day_is_done(me_conn, pushed):
    past_intro(me_conn)
    provider = FakeProvider({"nudge": {"interests": [], "ideas": [], "picks": [], "intro": ""}})
    assert nudge.run(me_conn, now_at(10), provider)["skipped"] == "nothing_good"
    assert nudge.due(me_conn, now_at(11)) is None
    assert pushed == []


def test_how_often_first_weeks_gap_less_and_silence(me_conn):
    today = config.today_local()
    assert nudge.weekly_cap(me_conn, today) == 3  # nothing sent yet: the first two weeks
    past_intro(me_conn, days_ago=30)
    assert nudge.weekly_cap(me_conn, today) == 4  # 보통
    nudge.set_prefs(me_conn, level="often")
    assert nudge.weekly_cap(me_conn, today) == 7
    nudge.less_often(me_conn)
    assert nudge.weekly_cap(me_conn, today) == 3
    nudge.less_often(me_conn)
    nudge.less_often(me_conn)  # at most two steps
    assert nudge.weekly_cap(me_conn, today) == 1
    nudge.set_prefs(me_conn, level="normal")  # choosing a level starts again
    assert nudge.weekly_cap(me_conn, today) == 4
    for days_ago in (9, 7, 5):  # three bundles left unanswered: one step down
        me_conn.execute("INSERT INTO nudges (day, kind, intro, created_at) VALUES (?, 'bundle', 'x', ?)",
                        ((today - timedelta(days=days_ago)).isoformat(), config.now_iso()))
    me_conn.commit()
    assert nudge.ignored_streak(me_conn, today) == 3
    assert nudge.weekly_cap(me_conn, today) == 2
    assert nudge.threshold(me_conn, today) > nudge.THRESHOLD


def test_a_message_waits_its_gap_and_the_weeks_cap(me_conn):
    past_intro(me_conn, days_ago=1)
    assert nudge.due(me_conn, now_at(10)) is None  # 보통 in the first weeks: every other day at most
    me_conn.execute("UPDATE nudges SET day=?", ((config.today_local() - timedelta(days=2)).isoformat(),))
    me_conn.commit()
    assert nudge.due(me_conn, now_at(10)) == "bundle"


def test_not_interested_rests_the_topic_and_an_answer_brings_one_step_back(me_conn, pushed):
    past_intro(me_conn)
    shared_app_by_another()
    done = nudge.run(me_conn, now_at(10), FakeProvider({"nudge": LLMError("down")}))
    item = nudge.get_nudge(me_conn, done["id"])["items"][0]
    assert nudge.react(me_conn, item["id"], "dismissed")["reaction"] == "dismissed"
    assert nudge.candidates(me_conn, config.today_local(), list(nudge.KINDS)) == []
    assert nudge.react(me_conn, 9999, "liked") is None
    with pytest.raises(ValueError):
        nudge.react(me_conn, item["id"], "loved")
    nudge.less_often(me_conn)
    nudge.react(me_conn, item["id"], "liked")
    assert nudge._less(me_conn) == 0


def test_the_chat_prompt_hears_what_the_assistant_said(me_conn, pushed):
    past_intro(me_conn)
    shared_app_by_another()
    nudge.run(me_conn, now_at(10), FakeProvider({"nudge": LLMError("down")}))
    text = nudge.history_text(me_conn, None)
    assert "비서(먼저 보냄" in text and "엄마님이 만든" in text
