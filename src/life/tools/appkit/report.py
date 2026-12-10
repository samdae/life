"""What the apps a member made tell the assistant (life.core.report): one Report for each active app
the member sees, read from its spec and records by life.tools.appkit.project (the dates to come, how
far it is, this week), with the lines other domains add to an app (registry.app_links: 관련 혜택).
Registered in routes.py with registry.add_report_provider; the assistant's templates draw it.
docs/impl/22-tools-appkit.md
"""

from __future__ import annotations

from life.core import registry
from life.core.push import dday_label
from life.core.report import AppRef, Coming, Notice, Progress, Report
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo


def _coming(e: dict, *, remind: bool = False) -> Coming:
    """A dated record (project.dated) as something coming. The key holds the date, so a moved date is
    a new row for the member who marked the old one 확인."""
    return Coming(key=f"a{e['app_id']}-r{e['record_id']}-{e['date']}", date=e["date"], title=e["title"],
                  url=f"/apps/{e['app_id']}", source=e["app_name"], icon=e["icon"] or "📋", remind=remind)


def build(ctx, app: dict, records: list[dict]) -> Report:
    today = ctx.today
    reminds = app.get("remind") is not False
    done = project.progress(app, records)
    nxt = project.next_due(app, records, today)
    week = project.week(app, records, today)
    summary = [text for n, text in ((week["coming"], f"이번 주 {week['coming']}건"),
                                    (week["done"], f"지난 7일 완료 {week['done']}건"),
                                    (week["late"], f"지난 일 {week['late']}건")) if n]
    if not summary and nxt is None:
        summary = [f"기록 {len(records)}건"]
    bits = ([f"{done['done']}/{done['total']} 완료"] if done else []) \
        + ([f"다음 {nxt['title']} {dday_label(nxt['days'])}"] if nxt else [])
    weekly = ""
    if records:
        weekly = f"{app['name']}: {', '.join(bits)}" if bits else f"{app['name']} 기록 {len(records)}건"
    return Report(
        app=AppRef(key=f"app{app['id']}", name=app["name"], icon=app.get("icon") or "📋",
                   color=app["spec"].get("color") or "green", url=f"/apps/{app['id']}", made=True),
        coming=[_coming(e, remind=reminds and e["days"] in project.REMIND_DAYS)
                for e in project.upcoming(app, records, today)],
        notices=[Notice("link", f"{link['label']} {link['count']}건", url=link["url"], style="note")
                 for link in registry.app_links(ctx, app) if link.get("count")],
        summary=summary, progress=Progress(done["done"], done["total"]) if done else None,
        next=_coming(nxt) if nxt else None, weekly=weekly)


def build_all(ctx) -> list[Report]:
    return [build(ctx, app, app_repo.list_records(ctx.me, app["id"]))
            for app in app_repo.list_apps(ctx.me, status="active")]
