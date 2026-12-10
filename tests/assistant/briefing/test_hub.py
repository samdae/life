"""The home and the briefing draw every app from its report (life.core.report): an app that reports
gets its part, its widget, its pill and its lines of the morning push without a template of its own,
and an app whose report fails leaves the rest standing. docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

from datetime import datetime, timedelta

from life.assistant.briefing import remind
from life.core import config, registry
from life.core.report import AppRef, Coming, Digest, Notice, Report, Tile


def section(page: str, sid: str) -> str:
    start = page.index(f'id="{sid}"')
    return page[start:page.index("</section>", start)]


def demo_app(monkeypatch, report, key="demo"):
    """A built-in app that exists for one test."""
    app = registry.App(key=key, name="데모", icon="🧪", color="blue", url=f"/{key}", order=50, report=report)
    monkeypatch.setitem(registry._apps, key, app)
    return app


def demo_report(told: list):
    def build(ctx) -> Report:
        day = (ctx.today + timedelta(days=2)).isoformat()
        rows = [Notice("new", f"소식 {n}", body="한 줄", url=f"/demo/{n}", due=day if n == 1 else None,
                       badge="새로", tone="blue") for n in range(1, 6)]
        return Report(
            app=AppRef(key="demo", name="데모", icon="🧪", color="blue", url="/demo"),
            tiles=[Tile("볼 것", 4, "/demo", "ok", sub="데모 · 4건"), Tile("물음", 2, "/demo/ask", "blue")],
            coming=[Coming(key=f"demo-1-{day}", date=day, title="데모 마감", url="/demo/1")],
            notices=[Notice("pending", "데모가 아직 준비 중이에요.", style="banner"),
                     Notice("ask", "물음이 2건 있어요.", "답해 주세요.", "/demo/ask", style="callout"),
                     *rows, Notice("old", "지난 소식 3건", url="/demo/old", style="note")],
            count=5, note="어제 것을 보여드려요.", facts=[Tile("급한 것", 2)], empty="볼 것이 없어요.",
            badge=2, badge_label="물음 2개",
            digest=Digest("볼 것 4건", ["새로 · 소식 1"], sent=lambda: told.append(True)))
    return build


def test_an_app_that_reports_gets_its_part_of_the_briefing(client, monkeypatch):
    demo_app(monkeypatch, demo_report([]))
    page = client.get("/briefing").text
    assert '<a class="pill pill-ok" href="#demo">볼 것 4</a>' in page  # its headline number, to its part
    assert '<a class="pill pill-blue" href="/demo/ask">물음 2</a>' in page  # its other tiles, to their own pages
    assert page.index("데모가 아직 준비 중이에요.") < page.index('id="today"')  # a banner stands on top
    coming = section(page, "today")
    assert '<span class="drow-main">데모 마감</span>' in coming and "🧪 데모" in coming and "D-2" in coming
    part = section(page, "demo")
    assert 'href="/demo"' in part and '<span class="count">5</span>' in part
    assert "어제 것을 보여드려요." in part and "급한 것 <strong>2</strong>" in part
    assert '<a class="notice notice-link" href="/demo/ask"><strong>물음이 2건 있어요.</strong> 답해 주세요.</a>' in part
    assert part.count('class="drow"') == 3 and "소식 3" in part and "소식 4" not in part  # the first rows
    assert "한 줄 · " in part and "까지 D-2" in part and ">새로</span>" in part  # body, due day, badge
    assert '<a href="/demo/old">지난 소식 3건</a>' in part and "데모 열기 · 2건 더" in part
    assert "볼 것이 없어요." not in part
    assert page.index('id="demo"') < page.index('id="apps"')  # the built-in apps, then the member's


def test_an_app_without_rows_says_so_and_one_without_a_report_has_no_part(client, monkeypatch):
    demo_app(monkeypatch, lambda ctx: Report(app=AppRef(key="demo", name="데모", url="/demo"), empty="볼 것이 없어요."))
    demo_app(monkeypatch, None, key="quiet")
    page = client.get("/briefing").text
    assert "볼 것이 없어요." in section(page, "demo") and "건 더" not in section(page, "demo")
    assert 'id="quiet"' not in page
    home = client.get("/apps").text
    assert 'data-app-key="quiet"' in home and 'data-app-key="demo"' in home  # both are apps of the home


def test_an_app_that_only_tells_the_chat_has_no_part_either(client, monkeypatch):
    """A report may carry only what the chat should know (주식칼럼's last trends): nothing to draw."""
    demo_app(monkeypatch, lambda ctx: Report(app=AppRef(key="demo", name="데모", url="/demo"),
                                             context="- 2026-12-09 엔비디아: 엇갈려요"))
    page = client.get("/briefing").text
    assert 'id="demo"' not in page and "엔비디아" not in page and 'id="stocks"' not in page
    home = client.get("/apps").text
    assert 'data-app-key="demo"' in home and "엔비디아" not in home


def test_the_home_shows_an_apps_headline_number_and_the_number_on_its_icon(client, monkeypatch):
    demo_app(monkeypatch, demo_report([]))
    page = client.get("/apps").text
    title = page[page.index('class="home-title"'):page.index("</h1>")]
    assert "할 일 1개" in title and "볼 것 4개" in title
    widgets = page[page.index('class="widgets"'):page.index('aria-label="앱"')]
    assert 'href="/demo"' in widgets and '<span class="widget-num">4</span>' in widgets
    assert '<span class="widget-label">볼 것</span>' in widgets and "데모 · 4건" in widgets
    grid = page[page.index('aria-label="앱"'):page.index("</nav>", page.index('aria-label="앱"'))]
    assert 'data-app-key="demo"' in grid and 'aria-label="물음 2개">2</span>' in grid
    assert "데모가 아직 준비 중이에요." in page and '<span class="drow-main">데모 마감</span>' in section(page, "today")


def test_a_report_that_fails_leaves_the_rest_of_the_briefing(client, monkeypatch):
    def broken(ctx):
        raise RuntimeError("no report today")

    demo_app(monkeypatch, broken, key="broken")
    for path in ("/briefing", "/apps"):
        r = client.get(path)
        assert r.status_code == 200, path
    page = client.get("/briefing").text
    assert 'id="broken"' not in page and 'id="benefits"' in page and 'id="today"' in page
    assert 'data-app-key="broken"' in client.get("/apps").text  # still an app of the home


def test_the_morning_push_carries_each_apps_own_part_and_tells_it_when_sent(client, me_conn, monkeypatch):
    told: list = []
    demo_app(monkeypatch, demo_report(told))
    pushed = []
    monkeypatch.setattr(remind, "_send", lambda conn, payload: pushed.append(payload) or {"sent": 1})
    now = datetime.now(config.TZ).replace(hour=9, minute=0)
    assert "remind" in remind.check(me_conn, now)
    assert pushed[0]["body"] == "볼 것 4건\n새로 · 소식 1" and told == [True]
    monkeypatch.setattr(remind, "_send", lambda conn, payload: {"sent": 0, "failed": 1})
    remind.check(me_conn, now + timedelta(days=1))
    assert told == [True]  # a push that did not go is not told as sent
