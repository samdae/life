import re
import sys
import types

import pytest

from life.apps.benefits.repo import runs as runs_repo
from life.core.profile import repo as profile_repo
from life.core import push
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError, LLMQuotaError
from life.apps.benefits.pipeline import daily
from life.assistant.briefing import remind


def judge_fn(prompt, files):
    keys = re.findall(r"^- (\S+): sources/\d+\.txt$", prompt, flags=re.M)
    return {"results": [{"item_key": k, "verdict": "해당", "headline": "신청하세요", "why": "w",
                         "importance": 1, "used_fields": [], "todo": [], "missing": [],
                         "quotes": []} for k in keys]}


def provider(**over):
    r = {"extract": {"items": [], "notes": ""}, "point": {"point_md": "메모"}, "judge": judge_fn}
    r.update(over)
    return FakeProvider(r)


@pytest.fixture(autouse=True)
def _everyone_ready(request, monkeypatch):
    """These tests use small profiles: the 30% rule has its own tests (marked `gate`)."""
    if "gate" not in request.keywords:
        monkeypatch.setattr(daily, "ready", lambda profile: True)


@pytest.fixture
def fakes(monkeypatch):
    calls = []
    import life.apps.benefits.collect.parse as parse
    import life.apps.benefits.collect.run as run
    import life.apps.benefits.collect.sources as sources
    monkeypatch.setattr(sources, "seed_sources", lambda conn: calls.append("seed"))
    monkeypatch.setattr(run, "collect_all", lambda conn, **kw: calls.append("collect") or {"new_documents": 2})
    monkeypatch.setattr(parse, "parse_pending", lambda conn: calls.append("parse") or {"parsed": 1})
    push = types.ModuleType("life.core.push")
    push.sent = []
    push.send_briefing_push = lambda conn, briefing: push.sent.append(briefing["id"]) or {"sent": 1, "removed": 0, "failed": 0}
    monkeypatch.setitem(sys.modules, "life.core.push", push)
    monkeypatch.setattr(remind, "morning_sent", lambda conn, now: True)  # the run pushes on its own
    return types.SimpleNamespace(calls=calls, push=push)


def last_run(me_conn):
    return runs_repo.list_runs(me_conn, limit=1)[0]


def test_full_run_ok(policy_conn, me_conn, put_item, fakes):
    put_item()
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    push.upsert_subscription(me_conn, endpoint="https://p/1", p256dh="a", auth="b")
    fp = provider()
    stats = daily.run_daily(provider=fp)
    assert stats["status"] == "ok" and list(stats["steps"]) == list(daily.ALL_STEPS)
    assert fakes.calls == ["seed", "collect", "parse"]
    assert stats["steps"]["brief"]["entries"] == 1 and stats["llm_calls"] == 3
    assert fakes.push.sent and benefit_repo.get_briefing(me_conn)["pushed_at"]
    run = last_run(me_conn)
    assert run["job"] == "daily" and run["status"] == "ok" and run["finished_at"]
    # a second run does not push the same briefing again
    daily.run_daily(provider=fp, steps=["brief", "push"])
    assert len(fakes.push.sent) == 1


def test_before_the_morning_push_the_run_leaves_its_push_to_it(policy_conn, me_conn, put_item, fakes,
                                                                monkeypatch):
    put_item()
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    push.upsert_subscription(me_conn, endpoint="https://p/1", p256dh="a", auth="b")
    monkeypatch.setattr(remind, "morning_sent", lambda conn, now: False)
    monkeypatch.setattr(remind, "QUIET_FROM_HOUR", 25)  # whatever the hour the test runs at
    stats = daily.run_daily(provider=provider())
    assert stats["steps"]["push"] == {"skipped": "left_to_morning_push"}
    assert fakes.push.sent == [] and benefit_repo.get_briefing(me_conn)["pushed_at"] is None


def test_already_running(me_conn, fakes):
    runs_repo.start_run(me_conn, "daily")
    assert daily.run_daily(provider=provider()) == {"skipped": "already_running"}
    assert fakes.calls == []


def test_missing_packages_are_skipped(policy_conn, me_conn, put_item, monkeypatch):
    for name in ("life.apps.benefits.collect.run", "life.apps.benefits.collect.parse", "life.core.push"):
        monkeypatch.setitem(sys.modules, name, None)
    put_item()
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    push.upsert_subscription(me_conn, endpoint="https://p/1", p256dh="a", auth="b")
    stats = daily.run_daily(provider=provider())
    assert stats["steps"]["collect"] == {"skipped": "not_available"}
    assert stats["steps"]["parse"] == {"skipped": "not_available"}
    assert stats["steps"]["push"] == {"skipped": "not_available"}
    assert stats["status"] == "ok" and stats["steps"]["brief"]["entries"] == 1
    assert benefit_repo.get_briefing(me_conn)["pushed_at"] is None


def test_step_failure_isolated(policy_conn, me_conn, fakes, monkeypatch):
    import life.apps.benefits.collect.run as run
    def boom(conn, **kw):
        raise RuntimeError("network down")
    monkeypatch.setattr(run, "collect_all", boom)
    stats = daily.run_daily(provider=provider())
    assert stats["status"] == "partial" and stats["steps"]["collect"] == {"error": "network down"}
    assert "parse" in fakes.calls and stats["steps"]["brief"]["entries"] == 0
    assert last_run(me_conn)["status"] == "partial"


def test_all_failed_is_error(me_conn, fakes, monkeypatch):
    import life.apps.benefits.collect.run as run
    monkeypatch.setattr(run, "collect_all", lambda conn, **kw: 1 / 0)
    stats = daily.run_daily(steps=["collect"], provider=provider())
    assert stats["status"] == "error"
    assert last_run(me_conn)["status"] == "error" and last_run(me_conn)["error"]


@pytest.mark.parametrize("exc,label", [(LLMQuotaError("q"), "quota"), (LLMError("down"), "llm_error")])
def test_llm_stop_skips_later_llm_steps(policy_conn, me_conn, mk_doc, fakes, exc, label):
    mk_doc()
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    stats = daily.run_daily(provider=provider(extract=exc))
    assert stats["stopped"] == label and stats["status"] == "partial"
    assert stats["steps"]["point"] == {"skipped": label} and stats["steps"]["match"] == {"skipped": label}
    assert "entries" in stats["steps"]["brief"] and "push" in stats["steps"]
    assert policy_repo.list_sections(policy_conn, status="pending")


def test_budget_shared_and_steps_subset(policy_conn, me_conn, mk_doc, fakes):
    mk_doc()
    mk_doc(url="https://x/2")
    stats = daily.run_daily(steps=["extract", "brief"], provider=provider(), max_llm_calls=1)
    assert stats["stopped"] == "budget" and list(stats["steps"]) == ["extract", "brief"]
    assert fakes.calls == []


def test_extraction_leaves_calls_for_judging(policy_conn, me_conn, mk_doc, put_item, fakes):
    put_item()  # one item to judge; its own section is still pending too
    for n in range(9):
        mk_doc(url=f"https://x/more{n}")
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    stats = daily.run_daily(provider=provider(), max_llm_calls=10)
    assert stats["steps"]["extract"]["sections"] == 5 and stats["steps"]["extract"]["stopped"] == "budget"
    assert stats["steps"]["point"] == {"chars": 2} and stats["steps"]["match"]["judged"] == 1
    assert stats["llm_calls"] == 7 and stats["status"] == "partial" and stats["stopped"] == "budget"
    assert len(policy_repo.list_sections(policy_conn, status="pending")) == 5


def test_extraction_alone_may_use_every_call(policy_conn, me_conn, mk_doc, fakes):
    for n in range(10):
        mk_doc(url=f"https://x/doc{n}")
    stats = daily.run_daily(steps=["extract", "brief"], provider=provider(), max_llm_calls=10)
    assert stats["steps"]["extract"]["sections"] == 10 and stats["stopped"] is None
    assert stats["llm_calls"] == 10 and stats["status"] == "ok"


def test_passed_deadline_leaves_the_briefing(policy_conn, me_conn, put_item, extracted, fakes, monkeypatch):
    from datetime import date
    due = {"text": "납부", "due": "2026-12-15", "due_text": None, "documents": [], "quote": None}
    item = put_item(extracted(title="종합부동산세 납부", kind="deadline", actions=[due]))
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    monkeypatch.setattr("life.core.config.today_local", lambda: date(2026, 12, 10))
    stats = daily.run_daily(steps=["point", "match", "brief"], provider=provider())
    assert stats["steps"]["brief"]["entries"] == 1
    monkeypatch.setattr("life.core.config.today_local", lambda: date(2026, 12, 16))
    stats = daily.run_daily(steps=["brief"], provider=provider())
    assert stats["steps"]["brief"]["entries"] == 0
    assert policy_repo.get_item(policy_conn, item["id"])["status"] == "종료"


@pytest.mark.gate
def test_members_under_30_percent_get_no_benefit_search(policy_conn, me_conn, put_item, fakes, fill_profile):
    put_item()
    profile_repo.set_profile_values(me_conn, {"total_salary": 50_000_000})
    fp = provider()
    stats = daily.run_daily(provider=fp)
    assert stats["members"] == []
    for name in daily.MEMBER_STEPS:
        assert stats["steps"][name] == {"skipped": "no_member_ready"}
    assert benefit_repo.get_briefing(me_conn) is None and not any(c["task"] in ("point", "judge") for c in fp.calls)
    fill_profile(me_conn)
    stats = daily.run_daily(provider=fp, steps=["point", "match", "brief"])
    assert stats["members"] == ["나"] and stats["steps"]["brief"]["entries"] >= 0
    assert benefit_repo.get_briefing(me_conn) is not None


@pytest.mark.gate
def test_each_ready_member_gets_their_own_run(policy_conn, me_conn, put_item, fakes, fill_profile):
    from life.core import family as family_repo
    from life.core.db.conn import connect_member

    put_item()
    fill_profile(me_conn, total_salary=50_000_000)
    wife = family_repo.add_member(me_conn, "아내")
    late = family_repo.add_member(me_conn, "동생")  # under 30%: no search
    her = connect_member(wife)
    try:
        fill_profile(her, total_salary=40_000_000)
    finally:
        her.close()
    connect_member(late).close()
    stats = daily.run_daily(provider=provider(), steps=["point", "match", "brief"], max_llm_calls=20)
    assert stats["members"] == ["나", "아내"]
    assert set(stats["steps"]["brief"]["members"]) == {"나", "아내"}
    her = connect_member(wife)
    try:
        assert benefit_repo.get_briefing(her) is not None
        assert benefit_repo.list_matches(her)
    finally:
        her.close()
    other = connect_member(late)
    try:
        assert benefit_repo.get_briefing(other) is None
    finally:
        other.close()
    assert runs_repo.list_runs(me_conn, limit=1)[0]["status"] in ("ok", "partial")


def test_no_weekly_list_on_mondays(policy_conn, me_conn, fakes, monkeypatch):
    # the weekly 걸러낸 것 list was only reachable through 지난 브리핑, which is gone (2026-12-08)
    from datetime import date
    monkeypatch.setattr("life.core.config.today_local", lambda: date(2026, 12, 7))
    stats = daily.run_daily(steps=["brief"], provider=provider())
    assert "weekly_entries" not in stats["steps"]["brief"]
    assert benefit_repo.get_briefing(me_conn, kind="weekly") is None
