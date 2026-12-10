"""What the apps a member made tell the assistant (life.tools.appkit.report): one report per active
app, in the shape every app reports in (life.core.report). The assistant's pages and pushes are tested
in tests/assistant/briefing."""

from __future__ import annotations

from datetime import date

from life.core import registry
from life.core.context import Ctx
from life.tools.appkit import report
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

TODAY = date(2026, 12, 8)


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


def diary() -> dict:
    return validate_spec({
        "name": "일기", "icon": "📔", "description": "", "color": "blue",
        "collections": [{"key": "main", "label": "일기", "single": False, "fields": [
            f("text", "내용", "longtext", required=True)]}],
        "links": [],
    })


def task(conn, app_id, title, due, status="예정"):
    return app_repo.add_record(conn, app_id, {"title": title, "due": due, "status": status}, "tasks")


def reports(me_conn) -> dict:
    with Ctx(me=me_conn, member_id=1, today=TODAY) as ctx:
        return {r.app.name: r for r in report.build_all(ctx)}


def test_a_project_reports_its_dates_how_far_it_is_and_what_is_next(me_conn):
    app = app_repo.create_app(me_conn, wedding())
    first = task(me_conn, app, "드레스 투어", "2026-12-09")
    task(me_conn, app, "청첩장 주문", "2026-12-10")  # coming, but not a reminder day
    task(me_conn, app, "예식장 계약", "2026-12-01", "완료")
    task(me_conn, app, "청첩장 시안", "2026-12-06")  # late
    task(me_conn, app, "본식", "2027-03-01")
    r = reports(me_conn)["결혼 준비"]
    assert (r.app.key, r.app.url, r.app.icon, r.app.color, r.app.made) == (f"app{app}", f"/apps/{app}", "💍", "pink", True)
    assert [(c.title, c.date, c.remind) for c in r.coming] == [("드레스 투어", "2026-12-09", True),
                                                               ("청첩장 주문", "2026-12-10", False)]
    assert r.coming[0].key == f"a{app}-r{first}-2026-12-09" and r.coming[0].url == f"/apps/{app}"
    assert (r.coming[0].source, r.coming[0].icon) == ("결혼 준비", "💍")
    assert (r.progress.done, r.progress.total) == (1, 5)
    assert (r.next.title, r.next.date) == ("드레스 투어", "2026-12-09")
    assert r.summary == ["이번 주 2건", "지난 7일 완료 1건", "지난 일 1건"]  # the done one was marked just now
    assert r.weekly == "결혼 준비: 1/5 완료, 다음 드레스 투어 내일"
    assert not r.tiles and not r.notices and r.digest is None


def test_an_app_with_reminders_off_is_not_said_in_the_push_and_one_without_dates_counts_its_records(me_conn):
    quiet = app_repo.create_app(me_conn, wedding("이사 준비"))
    task(me_conn, quiet, "짐 싸기", "2026-12-09")
    app_repo.set_app_remind(me_conn, quiet, False)
    notes = app_repo.create_app(me_conn, diary())
    app_repo.add_record(me_conn, notes, {"text": "오늘은 맑음"}, "main")
    empty = app_repo.create_app(me_conn, wedding("빈 앱"))
    old = app_repo.create_app(me_conn, wedding("지난 여행"))
    task(me_conn, old, "체크인", "2026-12-09")
    app_repo.set_app_status(me_conn, old, "archived")
    got = reports(me_conn)
    assert set(got) == {"이사 준비", "일기", "빈 앱"}  # an archived app does not report
    assert [(c.title, c.remind) for c in got["이사 준비"].coming] == [("짐 싸기", False)]
    assert got["일기"].summary == ["기록 1건"] and got["일기"].weekly == "일기 기록 1건"
    assert got["일기"].progress is None and got["일기"].next is None and not got["일기"].coming
    assert got["빈 앱"].summary == ["기록 0건"] and got["빈 앱"].weekly == ""  # nothing to say in the weekly push
    assert empty and notes


def test_lines_other_domains_add_to_an_app_show_as_notes(me_conn, monkeypatch):
    app = app_repo.create_app(me_conn, wedding())
    monkeypatch.setattr(registry, "_app_links", [
        lambda ctx, row: [{"label": "관련 혜택", "url": f"/apps/{row['id']}/benefits", "count": 2},
                          {"label": "관련 소식", "url": "/news", "count": 0}]])
    r = reports(me_conn)["결혼 준비"]
    assert [(n.title, n.url, n.style) for n in r.notices] == [("관련 혜택 2건", f"/apps/{app}/benefits", "note")]
