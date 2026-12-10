"""life.core.report and the registry's reports(): one shape, and one app's trouble stays its own."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from life.core import registry
from life.core.report import AppRef, Coming, Notice, Report, Tile


@pytest.fixture
def scratch_registry(monkeypatch):
    monkeypatch.setattr(registry, "_apps", {})
    monkeypatch.setattr(registry, "_report_providers", [])


def test_report_defaults_and_top_notices():
    app = registry.App(key="benefits", name="정부 혜택", icon="🏛️", color="teal", url="/benefits")
    report = Report(app=AppRef.of(app), tiles=[Tile("확인할 혜택", 3, "/benefits", "warn")],
                    coming=[Coming(key="item:4:2026-12-20", date="2026-12-20", title="월세 세액공제", url="/items/4")],
                    notices=[Notice("ending", "곧 끝나요", level=1), Notice("new", "새로 찾았어요"),
                             Notice("ref", "참고", level=3)])
    assert (report.app.key, report.app.name, report.app.url) == ("benefits", "정부 혜택", "/benefits")
    assert [n.kind for n in report.top_notices()] == ["ending"]
    assert [n.kind for n in report.top_notices(2)] == ["ending", "new"]
    assert report.badge == 0 and report.ideas == [] and report.progress is None and report.extra == {}


def test_reports_come_in_app_order_then_the_providers(scratch_registry):
    def report_of(key):
        return lambda ctx: Report(app=AppRef(key=key, name=key))

    registry.register(registry.App(key="stocks", name="주식칼럼", icon="📈", color="blue", url="/stocks", order=20,
                                   report=report_of("stocks")))
    registry.register(registry.App(key="benefits", name="정부 혜택", icon="🏛️", color="teal", url="/benefits",
                                   order=10, report=report_of("benefits")))
    registry.register(registry.App(key="quiet", name="말 없는 앱", icon="·", color="gray", url="/quiet", order=5))
    registry.add_report_provider(lambda ctx: [Report(app=AppRef(key="app3", name="가계부")),
                                              Report(app=AppRef(key="app4", name="이사"))])
    registry.add_report_provider(lambda ctx: None)
    got = registry.reports(SimpleNamespace(member_id=1))
    assert [r.app.key for r in got] == ["benefits", "stocks", "app3", "app4"]


def test_an_app_that_fails_to_report_is_left_out(scratch_registry, caplog):
    def broken(ctx):
        raise RuntimeError("no such table")

    registry.register(registry.App(key="a", name="a", icon="", color="", url="/a", order=1, report=broken))
    registry.register(registry.App(key="b", name="b", icon="", color="", url="/b", order=2,
                                   report=lambda ctx: Report(app=AppRef(key="b", name="b"))))
    got = registry.reports(SimpleNamespace(member_id=1))
    assert [r.app.key for r in got] == ["b"]
    assert "a" in caplog.text
