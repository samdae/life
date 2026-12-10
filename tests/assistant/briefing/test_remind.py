"""The morning push of the master briefing (the coming dates in the apps and today's benefits),
and the weekly look at the projects (life.assistant.briefing.remind), both read from the reports of
the apps (life.core.report). docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

import threading
from datetime import datetime

import pytest

from life.apps.benefits.repo import member as benefit_repo
from life.assistant.briefing import remind
from life.core import config, registry
from life.core.context import Ctx
from life.core.db import kv
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

MONDAY = datetime(2026, 12, 7, 9, 0, tzinfo=config.TZ)
TUESDAY = datetime(2026, 12, 8, 9, 0, tzinfo=config.TZ)


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def wedding(name="결혼 준비") -> dict:
    return validate_spec({
        "name": name, "icon": "💍", "description": "", "color": "pink",
        "collections": [{"key": "tasks", "label": "할 일", "single": False, "fields": [
            f("title", "할 일", "text", required=True), f("due", "언제까지", "date"),
            f("status", "상태", "choice", options=["예정", "완료"])]}],
        "links": [],
    })


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(remind, "_send", lambda conn, payload: out.append(payload) or {"sent": 1})
    return out


def task(conn, app_id, title, due, status="예정"):
    return app_repo.add_record(conn, app_id, {"title": title, "due": due, "status": status}, "tasks")


def test_due_soon_counts_open_records_at_the_reminder_days_of_apps_with_reminders_on(me_conn):
    app = app_repo.create_app(me_conn, wedding())
    task(me_conn, app, "오늘", "2026-12-08")
    task(me_conn, app, "내일", "2026-12-09")
    task(me_conn, app, "사흘 뒤", "2026-12-11")
    task(me_conn, app, "일주일 뒤", "2026-12-15")
    task(me_conn, app, "이틀 뒤", "2026-12-10")  # not a reminder day
    task(me_conn, app, "끝난 일", "2026-12-09", "완료")  # done
    task(me_conn, app, "지난 일", "2026-12-01")  # late, not coming
    quiet = app_repo.create_app(me_conn, wedding("이사 준비"))
    task(me_conn, quiet, "짐 싸기", "2026-12-09")
    app_repo.set_app_remind(me_conn, quiet, False)
    old = app_repo.create_app(me_conn, wedding("지난 여행"))
    task(me_conn, old, "체크인", "2026-12-09")
    app_repo.set_app_status(me_conn, old, "archived")
    with Ctx(me=me_conn, member_id=1, today=TUESDAY.date()) as ctx:
        due = remind.due_soon(registry.reports(ctx), TUESDAY.date())
    assert sorted(e["title"] for e in due) == ["내일", "사흘 뒤", "오늘", "일주일 뒤"]
    assert {e["url"] for e in due} == {f"/apps/{app}"} and [e["days"] for e in due] == [0, 1, 3, 7]


def test_one_morning_push_a_day_says_what_is_due(me_conn, sent):
    app = app_repo.create_app(me_conn, wedding())
    task(me_conn, app, "드레스 투어 (강남 OO샵)", "2026-12-09")
    task(me_conn, app, "청첩장 주문", "2026-12-11")
    assert remind.check(me_conn, TUESDAY) == {"remind": {"sent": 1}}
    assert sent == [{"title": "오늘 브리핑", "url": "/briefing", "tag": "briefing",
                     "body": "할 일 2건\n내일 · 드레스 투어 (강남 OO샵) (결혼 준비)\nD-3 · 청첩장 주문 (결혼 준비)"}]
    assert remind.check(me_conn, TUESDAY.replace(hour=15)) == {}  # once a day
    assert remind.morning_sent(me_conn, TUESDAY) and not remind.morning_sent(me_conn, TUESDAY.replace(day=9))
    other = app_repo.create_app(me_conn, wedding("이사 준비"))
    task(me_conn, other, "짐 싸기", "2026-12-10")
    remind.check(me_conn, TUESDAY.replace(day=9))
    assert sent[-1]["body"] == "할 일 2건\n오늘 · 드레스 투어 (강남 OO샵) (결혼 준비)\n내일 · 짐 싸기 (이사 준비)"  # two apps, one push
    assert len(sent) == 2


def briefing(conn, day="2026-12-08", notify=3):
    return benefit_repo.save_briefing(conn, day=day, kind="daily", title="오늘", body={}, entry_count=5,
                                 notify_count=notify)


def test_the_morning_push_carries_the_benefits_of_todays_briefing_once(me_conn, sent):
    app = app_repo.create_app(me_conn, wedding())
    task(me_conn, app, "드레스 투어", "2026-12-09")
    bid = briefing(me_conn)
    briefing(me_conn, day="2026-12-07", notify=9)  # yesterday's does not count
    assert "remind" in remind.check(me_conn, TUESDAY)
    assert sent == [{"title": "오늘 브리핑", "body": "할 일 1건 · 확인할 혜택 3건\n내일 · 드레스 투어 (결혼 준비)",
                     "url": "/briefing", "tag": "briefing"}]
    assert benefit_repo.get_briefing_by_id(me_conn, bid)["pushed_at"]  # the daily run will not push it again


def test_benefits_alone_make_a_morning_push_and_a_pushed_or_empty_briefing_does_not(me_conn, sent):
    bid = briefing(me_conn)
    remind.check(me_conn, TUESDAY)
    assert sent == [{"title": "오늘 브리핑", "body": "확인할 혜택 3건", "url": "/briefing", "tag": "briefing"}]
    benefit_repo.mark_briefing_pushed(me_conn, briefing(me_conn, day="2026-12-09"))
    briefing(me_conn, day="2026-12-10", notify=0)
    remind.check(me_conn, TUESDAY.replace(day=9))
    remind.check(me_conn, TUESDAY.replace(day=10))
    assert len(sent) == 1 and benefit_repo.get_briefing_by_id(me_conn, bid)["pushed_at"]


def test_a_failed_morning_push_leaves_the_briefing_to_push_again(me_conn, monkeypatch):
    monkeypatch.setattr(remind, "_send", lambda conn, payload: {"sent": 0, "failed": 1})
    bid = briefing(me_conn)
    remind.check(me_conn, TUESDAY)
    assert not benefit_repo.get_briefing_by_id(me_conn, bid)["pushed_at"]


def test_nothing_due_sends_nothing_but_counts_the_day_as_done(me_conn, sent):
    app = app_repo.create_app(me_conn, wedding())
    assert remind.check(me_conn, TUESDAY) == {}
    task(me_conn, app, "드레스 투어", "2026-12-09")  # added later the same day
    assert remind.check(me_conn, TUESDAY.replace(hour=12)) == {}
    assert sent == []


def test_quiet_hours_and_the_remind_hour_setting(me_conn, sent, monkeypatch):
    app = app_repo.create_app(me_conn, wedding())
    task(me_conn, app, "드레스 투어", "2026-12-09")
    assert remind.check(me_conn, TUESDAY.replace(hour=7)) == {"skipped": "quiet_hours"}
    assert remind.check(me_conn, TUESDAY.replace(hour=22)) == {"skipped": "quiet_hours"}
    monkeypatch.setenv("LIFE_REMIND_HOUR", "10")
    assert remind.check(me_conn, TUESDAY.replace(hour=9)) == {"skipped": "quiet_hours"}
    assert sent == [] and kv.get(me_conn, remind.KV_DAY) is None
    assert "remind" in remind.check(me_conn, TUESDAY.replace(hour=10))


def test_the_weekly_look_goes_out_on_its_day_once_and_only_with_records(me_conn, sent, monkeypatch):
    app = app_repo.create_app(me_conn, wedding())
    assert remind.check(me_conn, MONDAY) == {}  # no records yet
    assert kv.get(me_conn, remind.KV_WEEK) == "2026-12-07"
    task(me_conn, app, "상견례", "2027-01-20")  # not due soon
    kv.set(me_conn, remind.KV_WEEK, "")
    assert remind.check(me_conn, MONDAY) == {"weekly": {"sent": 1}}
    assert sent == [{"title": "이번 주 프로젝트", "body": "진행 상황을 정리했어요.\n결혼 준비: 0/1 완료, 다음 상견례 D-44",
                     "url": "/briefing#apps", "tag": "weekly"}]
    assert remind.check(me_conn, MONDAY.replace(hour=18)) == {}
    kv.set(me_conn, remind.KV_DAY, "")
    assert remind.check(me_conn, TUESDAY) == {}  # not its day
    monkeypatch.setenv("LIFE_WEEKLY_WEEKDAY", "1")
    assert "weekly" in remind.check(me_conn, TUESDAY.replace(hour=10))


def test_the_worker_checks_until_stopped(monkeypatch):
    called = threading.Event()
    monkeypatch.setattr(remind, "check_now", lambda: called.set() or {})
    remind.start_worker(poll_seconds=0.01)
    try:
        assert called.wait(2)
        remind.start_worker(poll_seconds=0.01)  # a second start keeps the one thread
        assert sum(t.name == "life-remind-worker" for t in threading.enumerate()) == 1
    finally:
        remind.stop_worker()
    assert not any(t.name == "life-remind-worker" for t in threading.enumerate())
