"""What the home and the briefing show, and the counts the chat's header carries.

Everything about an app comes from its report (life.core.report, gathered by registry.reports): the
dates to come, its headline number, its rows and notes, how far a project is. The hub puts the reports
together (one list of what is coming, by date) and the templates draw every app the same way
(ui/report.tsx). The hub itself knows no app.

docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date

from fastapi import Request
from fastapi.responses import Response

from life.assistant.suggest import nudge
from life.core import registry
from life.core.context import Ctx
from life.core.db import kv
from life.core.db import util as db_util
from life.core.db.conn import OWNER_ID
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web import server
from life.tools.appkit import repo as app_repo

KV_HOME = "home_screen"  # what / opens: the home (apps) or the briefing, chosen in 설정
HOME_CHOICES = ("apps", "briefing")
KV_COMING_SEEN = "coming_seen"  # {row key: its date}: 다가오는 일 rows the member marked 확인 (hidden until the date changes)
KV_APP_ORDER = "app_order"  # the member's order of the home's app icons (keys of _grid_items), set by dragging
HUB_TOP_ENTRIES = 3  # rows of an app's part the briefing shows; the rest is in the app


def seen_rows(me, today) -> dict[str, str]:
    """The rows the member marked 확인, without those whose day has passed (kept small)."""
    try:
        seen = json.loads(kv.get(me, KV_COMING_SEEN) or "{}")
    except ValueError:
        seen = {}
    today_s = today.isoformat()
    return {k: d for k, d in seen.items() if isinstance(d, str) and d >= today_s} if isinstance(seen, dict) else {}


def coming_rows(me, reports: list, today: date, *, hidden: bool = True) -> list[dict]:
    """What is coming across the apps, for the top of the home and the briefing: every report's
    Coming in one list by date. A row the member marked 확인 stays hidden (its key holds its date,
    so a moved date shows it again); hidden=False lists those too."""
    rows = [{"key": c.key, "date": c.date, "days": (date.fromisoformat(c.date) - today).days, "title": c.title,
             "icon": c.icon or r.app.icon, "source": c.source or r.app.name, "url": c.url, "remind": c.remind}
            for r in reports for c in r.coming]
    if hidden:
        seen = seen_rows(me, today)
        rows = [r for r in rows if r["key"] not in seen]
    rows.sort(key=lambda r: (r["date"], r["title"]))
    return rows


def app_order(me) -> list[str]:
    """The member's order of the home's app icons (keys of _grid_items); [] until they move one."""
    try:
        order = json.loads(kv.get(me, KV_APP_ORDER) or "[]")
    except ValueError:
        return []
    return [k for k in order if isinstance(k, str)] if isinstance(order, list) else []


def _grid_items(me, reports: list) -> list[dict]:
    """The home's app icons in the member's order (KV_APP_ORDER; new ones at the end in the
    default order: the built-in apps, then the member's apps by id). An app's report gives the
    number on its icon."""
    by_key = {r.app.key: r for r in reports}
    items = []
    for a in registry.apps():
        r = by_key.get(a.key)
        items.append({"key": a.key, "url": a.url, "icon": a.icon, "name": a.name, "color": a.color,
                      "badge": r.badge if r else 0, "badge_label": r.badge_label if r else ""})
    items += [{"key": r.app.key, "url": r.app.url, "icon": r.app.icon, "name": r.app.name, "color": r.app.color,
               "badge": r.badge, "badge_label": r.badge_label} for r in reports if r.app.made]
    rank = {k: i for i, k in enumerate(app_order(me))}
    return sorted(items, key=lambda it: (rank.get(it["key"], len(rank)), items.index(it)))


def _unseen_nudge(me, today: date) -> dict | None:
    return nudge.unseen(me, today)


def gather(ctx: Ctx) -> dict:
    """What the home and the briefing show: what is coming in every app, then each app's report
    (the built-in apps, then the apps the member made), and the counts the chat's header carries."""
    me, today = ctx.me, ctx.today
    reports = registry.reports(ctx)
    builtin = [r for r in reports if not r.app.made and r.shows()]
    coming = coming_rows(me, reports, today)
    heads = [(r, r.tiles[0]) for r in builtin if r.tiles]
    counts = {"todo": len(coming), "questions": sum(r.badge for r in builtin)}
    counts.update({r.app.key: tile.value for r, tile in heads})
    return {"today": today, "coming": coming, "reports": builtin, "made": [r for r in reports if r.app.made],
            "all_reports": reports, "heads": heads, "counts": counts, "top": HUB_TOP_ENTRIES,
            "banners": [n for r in reports for n in r.styled("banner")],
            "busy": bool(coming or any(tile.value for _r, tile in heads)),
            "profile_empty": not profile_repo.get_profile(me), "share": profile_view.share_of(me),
            "nudge": _unseen_nudge(me, today)}


def build(policy, me) -> dict:
    """gather() for a caller that holds only its connections (the chat page's header counts)."""
    return gather(Ctx(me=me, member_id=db_util.member_of(me) or OWNER_ID, _policy=policy))


def page_data(hub: dict) -> dict:
    """gather() as the React pages read it (ui/home.page.tsx, ui/briefing.page.tsx): plain values."""
    nudge_row = hub["nudge"]
    return {"coming": hub["coming"], "reports": [r.data() for r in hub["reports"]],
            "made": [r.data() for r in hub["made"]],
            "heads": [{"app": asdict(r.app), "tile": asdict(t)} for r, t in hub["heads"]],
            "counts": hub["counts"], "top": hub["top"], "banners": [asdict(n) for n in hub["banners"]],
            "busy": hub["busy"], "profile_empty": hub["profile_empty"], "share": hub["share"],
            "nudge": {"id": nudge_row["id"], "intro": nudge_row["intro"]} if nudge_row else None}


def briefing_page(request: Request, policy, me) -> Response:
    data = page_data(gather(Ctx.of(request, me, policy)))
    return server.page(request, "briefing", data, title="브리핑 · life", tab="briefing")


def home_page(request: Request, policy, me) -> Response:
    hub = gather(Ctx.of(request, me, policy))
    past = sorted(app_repo.list_apps(me, status="archived"),
                  key=lambda a: a.get("finished_at") or a["updated_at"], reverse=True)
    ring = next((r for r in hub["made"] if r.progress), None)
    data = page_data(hub)
    data.update(grid=_grid_items(me, hub["all_reports"]), ring=ring.data() if ring else None,
                past=[{"id": a["id"], "icon": a["icon"], "name": a["name"], "finished_at": a.get("finished_at"),
                       "summary_title": (a.get("summary") or {}).get("title")} for a in past])
    return server.page(request, "home", data, title="홈 · life", tab="apps")
