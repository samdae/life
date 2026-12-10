"""App server code (docs/impl/22-tools-appkit.md "Server code"): the runner, jobs and accounts."""
from datetime import datetime, timedelta

import pytest

from life.core import config
from life.tools.appkit import code as app_code
from life.tools.appkit import jobs as app_jobs
from life.tools.appkit import runner
from life.tools.appkit import spec as app_spec
from life.tools.appkit import repo as app_repo


def watch_spec(**over):
    raw = {"name": "캠핑 빈자리", "icon": "⛺", "description": "", "color": "green", "keywords": [], "links": [],
           "collections": [
               {"key": "dates", "label": "지켜볼 날짜", "single": False, "fed_by": "",
                "fields": [{"key": "day", "label": "날짜", "type": "date", "options": [], "required": True, "unit": ""}]},
               {"key": "found", "label": "찾은 자리", "single": False, "fed_by": "check",
                "fields": [{"key": "site", "label": "자리", "type": "text", "options": [], "required": True, "unit": ""},
                           {"key": "day", "label": "날짜", "type": "date", "options": [], "required": False, "unit": ""}]}],
           "jobs": [{"key": "check", "label": "빈자리 확인", "every": "30m", "when": "06:00-23:00", "weekdays": False,
                     "timeout": 60}],
           "actions": [{"key": "count", "label": "개수"}],
           "accounts": [{"key": "camp", "label": "캠핑장 계정", "fields": ["id", "password"]}]}
    raw.update(over)
    return app_spec.validate_spec(raw)


CODE = '''
from life.tools.toolkit import AccountMissing

def check(ctx):
    for r in ctx.records("dates"):
        got = ctx.store("found", {"site": "A-" + r["values"]["day"], "day": r["values"]["day"]}, key=("site",))
        if got["new"]:
            ctx.notify("자리 났어요", r["values"]["day"])
    new = ctx.diff("seen", [{"id": 1}, {"id": 2}], key="id")
    print("new", len(new))
    try:
        ctx.account("camp")
    except AccountMissing:
        ctx.log("no account")

def count(ctx, args):
    return {"found": len(ctx.records("found"))}
'''


def test_spec_keeps_code_parts_and_describes_them():
    spec = watch_spec()
    assert app_spec.has_code(spec) and spec["collections"][1]["fed_by"] == "check"
    assert spec["jobs"][0]["every"] == "30m" and spec["accounts"][0]["fields"] == ["id", "password"]
    text = "\n".join(app_spec.describe(spec))
    assert "빈자리 확인" in text and "캠핑장 계정" in text
    plain = watch_spec(jobs=[], actions=[], accounts=[])
    assert not app_spec.has_code(plain) and plain["collections"][1].get("fed_by") in (None, "")


def test_a_test_run_keeps_records_in_memory_and_collects_pushes(life_home):
    target = {"name": "캠핑 빈자리", "spec": watch_spec()}
    seed = [{"collection": "dates", "values": {"day": "2026-12-24"}}]
    out = runner.run(target, "check", member_id=1, test=True, code=CODE, seed=seed)
    assert out["ok"], out
    assert [n["title"] for n in out["notifications"]] == ["자리 났어요"]
    assert len(out["records"]["found"]) == 1
    logs = "\n".join(out["logs"])
    assert "new 2" in logs and "no account" in logs
    bad = runner.run(target, "count", member_id=1, test=True, code="def count(ctx, args):\n    1/0\n")
    assert not bad["ok"] and "ZeroDivisionError" in (bad["error"] + (bad.get("traceback") or ""))
    assert runner.run(target, "nope", member_id=1, test=True, code=CODE)["ok"] is False


def test_a_job_runs_for_real_records_and_stops_after_three_failures(life_home, me_conn, monkeypatch):
    pushed = []
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: pushed.append(payload))
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    app_repo.add_record(me_conn, app_id, {"day": "2026-12-24"}, "dates")
    app = app_repo.get_app(me_conn, app_id)
    app_code.write_code(app_id, CODE)
    out = app_jobs.run_job(app, "check", app["owner_id"])
    assert out["ok"], out
    assert [r["values"]["site"] for r in app_repo.list_records(me_conn, app_id, "found")] == ["A-2026-12-24"]
    assert app_jobs.run_job(app, "check", app["owner_id"])["notifications"] == []  # stored already: no push
    view = app_jobs.jobs_view(app)
    assert view[0]["last"]["ok"] is True and view[0]["stopped"] is False

    app_code.write_code(app_id, "def check(ctx):\n    raise RuntimeError('사이트가 바뀜')\n")
    assert app_code.read_code(app_id).startswith("def check") and app_code.undo_code(app_id)
    assert "ctx.store" in app_code.read_code(app_id)
    app_code.write_code(app_id, "def check(ctx):\n    raise RuntimeError('사이트가 바뀜')\n")
    for _ in range(3):
        app_jobs.run_job(app, "check", app["owner_id"])
    assert app_jobs.jobs_view(app)[0]["stopped"] is True
    assert len(pushed) == 1 and "멈췄어요" in pushed[0]["title"]
    now = datetime(2026, 12, 10, 12, 0, tzinfo=config.TZ)
    assert app_jobs.due_jobs(now) == []  # stopped: not due


def test_a_restart_ends_the_runs_it_cut_short(life_home, me_conn, monkeypatch):
    monkeypatch.delenv("LIFE_APP_API", raising=False)  # no containers to clean up here
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    app_code.write_code(app_id, CODE)
    app = app_repo.get_app(me_conn, app_id)
    app_repo.start_job_run(me_conn, app_id, "check", app["owner_id"])  # the life that ran it stopped
    now = (datetime.now(config.TZ) + timedelta(days=1)).replace(hour=12)
    assert app_jobs.due_jobs(now) == []  # it looks running
    assert app_jobs.recover() == 1 and app_jobs.recover() == 0
    last = app_repo.list_job_runs(me_conn, app_id, "check")[0]
    assert last["finished_at"] and not last["ok"] and last["error"] == app_jobs.INTERRUPTED
    assert [a["id"] for a, _ in app_jobs.due_jobs(now)] == [app_id]  # due again

    failed = {"finished_at": "x", "ok": 0, "error": "boom"}
    cut = {"finished_at": "x", "ok": 0, "error": app_jobs.INTERRUPTED}
    assert not app_jobs.stopped([failed, cut, failed])  # a restart is not the code's failure
    assert app_jobs.stopped([failed, cut, failed, failed])


def test_due_windows_and_gaps():
    job = {"every": "30m", "when": "06:00-23:00", "weekdays": True}
    wed_noon = datetime(2026, 12, 9, 12, 0, tzinfo=config.TZ)
    sat_noon = datetime(2026, 12, 12, 12, 0, tzinfo=config.TZ)
    assert app_jobs.in_window(job, wed_noon) and not app_jobs.in_window(job, sat_noon)
    assert not app_jobs.in_window({**job, "weekdays": False}, datetime(2026, 12, 9, 23, 30, tzinfo=config.TZ))
    assert app_jobs.in_window({"when": "22:00-02:00"}, datetime(2026, 12, 9, 1, 0, tzinfo=config.TZ))
    recent = [{"started_at": "2026-12-09T02:50:00Z", "finished_at": "2026-12-09T02:51:00Z", "ok": 1}]  # 11:50 KST
    assert not app_jobs.due({}, job, recent, wed_noon)
    assert app_jobs.due({}, job, recent, wed_noon.replace(hour=12, minute=21))
    running = [{"started_at": "2026-12-09T01:00:00Z", "finished_at": None, "ok": None}]
    assert not app_jobs.due({}, job, running, wed_noon)


def test_accounts_are_kept_per_member_and_never_shown(life_home):
    spec = watch_spec()
    app = {"id": 7, "spec": spec}
    assert app_code.accounts_view(1, app) == [{"key": "camp", "label": "캠핑장 계정", "fields": ["id", "password"],
                                              "filled": False}]
    with pytest.raises(ValueError):
        app_code.write_account(1, 7, spec["accounts"][0], {"id": "me"})  # every field
    app_code.write_account(1, 7, spec["accounts"][0], {"id": "me", "password": "pw"})
    assert app_code.accounts_view(1, app)[0]["filled"] is True and app_code.accounts_view(2, app)[0]["filled"] is False
    assert "pw" not in str(app_code.accounts_view(1, app))
    assert app_code.read_account(1, 7, "camp") == {"id": "me", "password": "pw"}
    app_code.delete_account(1, 7, "camp")
    assert app_code.read_account(1, 7, "camp") is None
