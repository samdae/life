"""먼저 말 거는 비서 (life/assistant/suggest/nudge.py)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from life.core import config
from life.tools.appkit.spec import validate_spec
from life.core.db import conn as db_conn
from life.core.db import kv
from life.core import family as family_repo
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError
from life.assistant.suggest import candidates, nudge, prefs, repo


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
    # the shared app is not listed as one the member made and already uses
    assert "- 장보기 같이 (엄마님이 만들어 같이 쓰는 앱, 쓰는 중)" in prompt
    assert "[가족이 만든 앱] 후보는 가족이 같이 쓰려고 새로 만든 앱이다" in prompt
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
    assert candidates.gather(me_conn, config.today_local(), list(nudge.KINDS)) == []
    assert nudge.react(me_conn, 9999, "liked") is None
    with pytest.raises(ValueError):
        nudge.react(me_conn, item["id"], "loved")
    nudge.less_often(me_conn)
    nudge.react(me_conn, item["id"], "liked")
    assert prefs.less_steps(me_conn) == 0


def test_the_chat_prompt_hears_what_the_assistant_said(me_conn, pushed):
    past_intro(me_conn)
    shared_app_by_another()
    nudge.run(me_conn, now_at(10), FakeProvider({"nudge": LLMError("down")}))
    text = nudge.history_text(me_conn, None)
    assert "비서(먼저 보냄" in text and "엄마님이 만든" in text


# --- only what the owner should know: 안 본 혜택 and 앱 챙기기 are gone (2026-12-10) -------------------


def project_spec(name="이사 준비"):
    """An app whose records can be done and have a date: what 앱 챙기기 looked at."""
    def f(key, label, type_, options=()):
        return {"key": key, "label": label, "type": type_, "options": list(options), "required": key == "title",
                "unit": ""}

    return validate_spec({
        "name": name, "icon": "📦", "description": "", "color": "blue",
        "collections": [{"key": "tasks", "label": "할 일", "single": False, "fields": [
            f("title", "할 일", "text"), f("due", "언제까지", "date"), f("status", "상태", "choice", ["예정", "완료"])]}],
        "links": [],
    })


def idle_and_nearly_done_apps(conn):
    """The member's own apps as 앱 챙기기 used to pick them: one left alone for three weeks with
    things to do, one with every record done."""
    long_ago = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%dT%H:%M:%SZ")
    soon = (config.today_local() + timedelta(days=5)).isoformat()
    idle = app_repo.create_app(conn, project_spec("이사 준비"))
    for title in ("짐 싸기", "전입신고", "인터넷 옮기기"):
        app_repo.add_record(conn, idle, {"title": title, "due": soon, "status": "예정"}, "tasks")
    done = app_repo.create_app(conn, project_spec("여행 준비"))
    for title in ("항공권", "숙소", "환전"):
        app_repo.add_record(conn, done, {"title": title, "due": soon, "status": "완료"}, "tasks")
    conn.execute("UPDATE app_records SET created_at=?, updated_at=?", (long_ago, long_ago))
    conn.commit()
    return idle, done


def test_benefits_not_looked_at_and_idle_apps_are_not_brought_up(me_conn, pushed, seeded_briefing):
    """A member with 해당 benefits nobody opened (seeded_briefing) and apps left alone or nearly done
    gets no suggestion about them: those belong to the briefing."""
    past_intro(me_conn)
    idle_and_nearly_done_apps(me_conn)
    today = config.today_local()
    assert set(nudge.KINDS) == set(nudge.KIND_LABELS) == {"app_idea", "shared_app", "interest_news"}
    assert candidates.gather(me_conn, today, list(nudge.KINDS)) == []
    assert candidates.gather(me_conn, today, ["benefit", "app_care"]) == []  # asked for by name: still nothing
    provider = FakeProvider({"nudge": {"interests": [], "ideas": [], "intro": "민수님, 찾아온 게 있어요.",
                                       "picks": [{"ref": "c1", "title": "혜택이 있어요", "body": "", "why": "",
                                                  "score": 1.0}]}})
    assert nudge.run(me_conn, now_at(10), provider) == {"skipped": "nothing_good", "candidates": 0,
                                                       "threshold": nudge.threshold(me_conn, today)}
    prompt = provider.calls[0]["prompt"]
    assert "받기로 한 종류: 새 앱 아이디어, 가족이 만든 앱, 관심 소식\n" in prompt
    assert "<후보>\n없음\n</후보>" in prompt
    for gone in ("정부 혜택", "앱 챙기기", "월세 세액공제를 신청하세요", "거의 끝났어요", "기록이 없어요"):
        assert gone not in prompt, gone
    assert pushed == [] and nudge.list_nudges(me_conn)[0]["kind"] == "intro"  # nothing new was sent


def test_the_codes_own_words_have_nothing_of_them_either(me_conn, pushed, seeded_briefing):
    past_intro(me_conn)
    idle_and_nearly_done_apps(me_conn)
    done = nudge.run(me_conn, now_at(10), FakeProvider({"nudge": LLMError("down")}))
    assert done["skipped"] == "nothing_good" and pushed == []


def test_a_choice_saved_with_the_removed_kinds_is_harmless(me_conn, pushed):
    past_intro(me_conn)
    kv.set(me_conn, prefs.KV_KINDS, json.dumps(["app_idea", "shared_app", "benefit", "app_care", "interest_news"]))
    assert nudge.kinds_of(me_conn) == ["app_idea", "shared_app", "interest_news"]
    kv.set(me_conn, prefs.KV_KINDS, json.dumps(["benefit", "shared_app", "app_care"]))
    assert nudge.kinds_of(me_conn) == ["shared_app"]
    assert nudge.due(me_conn, now_at(10)) == "bundle"
    shared_app_by_another()
    done = nudge.run(me_conn, now_at(10), FakeProvider({"nudge": LLMError("down")}))
    assert done["sent"] == "bundle" and done["items"] == 1

    kv.set(me_conn, prefs.KV_KINDS, json.dumps(["benefit", "app_care"]))  # only kinds that are gone: nothing to bring
    assert nudge.kinds_of(me_conn) == []
    me_conn.execute("UPDATE nudges SET day=?", ((config.today_local() - timedelta(days=3)).isoformat(),))
    kv.delete(me_conn, prefs.KV_DAY)
    assert nudge.due(me_conn, now_at(10)) is None
    assert nudge.run(me_conn, now_at(10)) == {"skipped": "not_due"}


def test_saving_a_choice_drops_the_removed_kinds_and_refuses_unknown_ones(me_conn):
    nudge.set_prefs(me_conn, kinds=["benefit", "interest_news", "app_care"])  # a page opened before they went
    assert json.loads(kv.get(me_conn, prefs.KV_KINDS)) == ["interest_news"]
    with pytest.raises(ValueError):
        nudge.set_prefs(me_conn, kinds=["interest_news", "spam"])
    assert nudge.kinds_of(me_conn) == ["interest_news"]


def old_bundle(conn, days_ago=2):
    """A message sent before the two kinds went, as its rows still are."""
    return repo.save(conn, day=(config.today_local() - timedelta(days=days_ago)).isoformat(), kind="bundle",
                       intro="민수님, 찾아온 게 있어요.", items=[
        {"kind": "benefit", "topic": "benefit:7", "title": "월세 세액공제", "body": "받을 수 있는 혜택인데 아직 안 보셨어요.",
         "url": "/items/7", "score": 0.7},
        {"kind": "app_care", "topic": "care:finish:3", "title": "'여행 준비' 거의 끝났어요", "body": "마무리할까요?",
         "say": "여행 준비 마무리해 줘", "score": 0.65}])


def test_old_messages_of_the_removed_kinds_still_read(me_conn, pushed):
    past_intro(me_conn, days_ago=9)
    nudge_id = old_bundle(me_conn)
    old = nudge.get_nudge(me_conn, nudge_id)
    assert [it["kind"] for it in old["items"]] == ["benefit", "app_care"]
    assert nudge.list_nudges(me_conn)[0]["id"] == nudge_id
    assert nudge.unseen(me_conn, config.today_local() - timedelta(days=1))["id"] == nudge_id
    text = nudge.history_text(me_conn, None)
    assert "월세 세액공제: 받을 수 있는 혜택인데" in text and '(해 줘 = "여행 준비 마무리해 줘")' in text
    assert nudge.kind_label("benefit") == nudge.kind_label("app_care") == nudge.kind_label("whatever") == "제안"
    assert nudge.react(me_conn, old["items"][0]["id"], "dismissed")["reaction"] == "dismissed"

    # the next message is made with those rows in the member's history: nothing fails, the labels are plain
    shared_app_by_another()
    provider = FakeProvider({"nudge": {"interests": [], "ideas": [], "intro": "", "picks": [
        {"ref": "c1", "title": "엄마가 앱을 만들었어요", "body": "같이 써 보세요.", "why": "", "score": 0.9}]}})
    done = nudge.run(me_conn, now_at(10), provider)
    assert done["sent"] == "bundle" and done["items"] == 1
    prompt = provider.calls[0]["prompt"]
    assert "[제안] 월세 세액공제 → 관심 없어요" in prompt and "[제안] '여행 준비' 거의 끝났어요 → 반응 없음" in prompt
    assert "benefit:7" in prompt  # the topic the member did not want rests, like any other


# --- the module was split (2026-12-10): the door still has what other domains use -------------------


def test_the_door_keeps_the_names_other_domains_use():
    """The briefing, the chat, 설정, boot and tests that seed a message find these on
    life.assistant.suggest.nudge, where all of it lived before the split."""
    for name in ("unseen", "history_text", "list_nudges", "mark_seen", "get_nudge", "react", "less_often",
                 "answer_intro", "level_of", "kinds_of", "set_prefs", "weekly_cap", "due", "threshold", "interests",
                 "start_worker", "stop_worker", "run", "check_now",
                 "KINDS", "KIND_LABELS", "LEVELS", "LEVEL_LABELS", "REACTIONS", "_save"):
        assert hasattr(nudge, name), name
    assert nudge.unseen is repo.unseen and nudge.weekly_cap is prefs.weekly_cap and nudge._save is repo.save


def test_check_now_looks_run_up_on_this_module_for_every_member(life_home, monkeypatch):
    """A test (or a caller) that replaces nudge.run is heard by check_now, and so by the worker."""
    from life.core.db import util as db_util

    family = db_conn.connect_family()
    try:
        other = family_repo.add_member(family, "엄마")
    finally:
        family.close()
    seen = []
    monkeypatch.setattr(nudge, "run", lambda conn, now, provider=None: seen.append(db_util.member_of(conn)) or "ran")
    assert nudge.check_now() == {1: "ran", other: "ran"}
    assert seen == [1, other]


def test_the_worker_starts_once_and_stops(life_home, monkeypatch):
    import threading

    ran = threading.Event()
    monkeypatch.setattr(nudge, "check_now", lambda: ran.set())
    nudge.start_worker(poll_seconds=30)
    try:
        first = nudge._thread
        nudge.start_worker(poll_seconds=30)  # already running: the same thread
        assert nudge._thread is first and first.is_alive()
        assert ran.wait(5)
    finally:
        nudge.stop_worker()
    assert nudge._thread is None and not first.is_alive()
