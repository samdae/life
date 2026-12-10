"""What the home and the briefing show, and the counts the chat's header carries.

Still built from the benefits' own views (benefit_views) and the app kit's records; it moves to the report
contract (life.core.report, docs/REFACTOR.md 3), where each app hands over data in one shape.

docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi import Request
from fastapi.responses import Response

from life.apps.benefits import views as benefit_views
from life.apps.benefits.repo import member as benefit_repo
from life.assistant.suggest import nudge
from life.core import config, registry
from life.core.db import kv
from life.core.profile import repo as profile_repo
from life.core.profile import view as profile_view
from life.core.web.server import render
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo

KV_HOME = "home_screen"  # what / opens: the home (apps) or the briefing, chosen in 설정
HOME_CHOICES = ("apps", "briefing")
KV_COMING_SEEN = "coming_seen"  # {row key: its date}: 다가오는 일 rows the member marked 확인 (hidden until the date changes)
KV_APP_ORDER = "app_order"  # the member's order of the home's app icons (keys of _grid_items), set by dragging
HUB_TOP_ENTRIES = 3


def seen_rows(me, today) -> dict[str, str]:
    """The rows the member marked 확인, without those whose day has passed (kept small)."""
    try:
        seen = json.loads(kv.get(me, KV_COMING_SEEN) or "{}")
    except ValueError:
        seen = {}
    today_s = today.isoformat()
    return {k: d for k, d in seen.items() if isinstance(d, str) and d >= today_s} if isinstance(seen, dict) else {}


def _coming_rows(me, view: dict | None, wallet: list[dict], today) -> list[dict]:
    """What is coming across the apps, for the top of the home and the briefing: the coming
    records of the owner's apps (life.tools.appkit.project; past days are not shown, 2026-12-10), the
    deadlines of the benefits briefing within urgent_days (not 참고), and benefits in use that end
    soon. By date. A row the member marked 확인 stays hidden (its key holds its date, so a moved
    date shows it again)."""
    rows = []
    benefits = registry.get("benefits")
    for a in app_repo.list_apps(me, status="active"):
        records = app_repo.list_records(me, a["id"])
        for e in project.upcoming(a, records, today):
            rows.append({"key": f"a{e['app_id']}-r{e['record_id']}-{e['date']}", "date": e["date"], "days": e["days"],
                         "title": e["title"], "icon": e["icon"] or "📋",
                         "source": e["app_name"], "url": f"/apps/{e['app_id']}"})
    today_s = today.isoformat()
    until = (today + timedelta(days=config.settings().urgent_days)).isoformat()
    seen: set = set()
    for g in (view or {}).get("groups") or []:
        if g.get("folded"):
            continue
        for c in g["categories"]:
            for e in c["entries"]:
                due = e.get("due")
                if due and today_s <= due <= until and e.get("item_id") not in seen:
                    seen.add(e.get("item_id"))
                    rows.append({"key": f"i{e['item_id']}-due-{due}", "date": due,
                                 "days": (date.fromisoformat(due) - today).days,
                                 "title": e.get("headline") or e.get("title") or "", "icon": benefits.icon,
                                 "source": f"{benefits.name} · 신청 기한", "url": f"/items/{e['item_id']}"})
    for c in wallet:
        if c["ending"] and c["item"]["id"] not in seen and c["until"] >= today_s:
            rows.append({"key": f"i{c['item']['id']}-end-{c['until']}", "date": c["until"],
                         "days": (date.fromisoformat(c["until"]) - today).days,
                         "title": c["item"]["title"], "icon": benefits.icon, "source": f"{benefits.name} · 쓰는 기간 끝남",
                         "url": f"/items/{c['item']['id']}"})
    hidden = seen_rows(me, today)
    rows = [r for r in rows if r["key"] not in hidden]
    rows.sort(key=lambda r: (r["date"], r["title"]))
    return rows


def _grid_items(me, apps: list[dict], open_questions: int) -> list[dict]:
    """The home's app icons in the member's order (KV_APP_ORDER; new ones at the end in the
    default order: the built-in apps, then the member's apps by id)."""
    items = [{"key": a.key, "url": a.url, "icon": a.icon, "name": a.name, "color": a.color,
              "badge": open_questions if a.key == "benefits" else 0,
              "badge_label": f"질문 {open_questions}개" if a.key == "benefits" else ""} for a in registry.apps()]
    items += [{"key": f"app{a['id']}", "url": f"/apps/{a['id']}", "icon": a.get("icon") or "📋", "name": a["name"],
               "color": a["spec"].get("color") or "green", "badge": 0, "badge_label": ""} for a in apps]
    try:
        order = json.loads(kv.get(me, KV_APP_ORDER) or "[]")
    except ValueError:
        order = []
    rank = {k: i for i, k in enumerate(order)} if isinstance(order, list) else {}
    return sorted(items, key=lambda it: (rank.get(it["key"], len(rank)), items.index(it)))


def _app_cards(policy, me, today) -> list[dict]:
    """Each active app the owner made, as the briefing shows it: progress, what is next, this
    week's counts and how many benefits relate to it."""
    cards = []
    for a in app_repo.list_apps(me, status="active"):
        records = app_repo.list_records(me, a["id"])
        cards.append({"app": a, "count": len(records), "progress": project.progress(a, records),
                      "next": project.next_due(a, records, today), "week": project.week(a, records, today),
                      "related": len(benefit_views.related_benefits(policy, me, a["spec"]))})
    return cards


def _unseen_nudge(me, today: date) -> dict | None:
    return nudge.unseen(me, today)


def build(policy, me) -> dict:
    """What the home and the briefing show, and the counts the chat's header carries: what is
    coming in every app, the benefits briefing with its top entries, the wallet."""
    today = config.today_local()
    briefing, note = benefit_views.latest_briefing(me)
    view = benefit_views.briefing_view(policy, me, briefing) if briefing else None
    wallet = benefit_views.wallet_cards(policy, me)
    top = []
    for g in (view or {}).get("groups") or []:
        if not g.get("folded"):
            top += [e for c in g["categories"] for e in c["entries"]]
    coming = _coming_rows(me, view, wallet, today)
    profile_empty = not profile_repo.get_profile(me)
    share = profile_view.share_of(me)
    questions = len(benefit_repo.list_questions(me, status="open"))
    return {"today": today, "note": note, "view": view, "coming": coming,
            "top": top[:HUB_TOP_ENTRIES], "shown": len(top), "wallet": wallet,
            "wallet_flagged": sum(1 for c in wallet if c["flagged"]),
            "profile_empty": profile_empty, "share": share, "benefits_app": registry.get("benefits"),
            "stocks_app": registry.get("stocks"),
            "open_questions": questions, "nudge": _unseen_nudge(me, today),
            "pending": benefit_views.pending_count(policy, me) if share["enough"] else 0,
            "counts": {"todo": len(coming), "questions": questions,
                       "benefits": int((briefing or {}).get("notify_count") or 0)}}


def briefing_page(request: Request, policy, me) -> Response:
    today = config.today_local()
    return render(request, "briefing.html", tab="briefing", cards=_app_cards(policy, me, today),
                  **build(policy, me))


def home_page(request: Request, policy, me) -> Response:
    hub = build(policy, me)
    cards = _app_cards(policy, me, hub["today"])
    past = sorted(app_repo.list_apps(me, status="archived"),
                  key=lambda a: a.get("finished_at") or a["updated_at"], reverse=True)
    return render(request, "home.html", tab="apps", apps=[c["app"] for c in cards], cards=cards,
                  grid=_grid_items(me, [c["app"] for c in cards], hub["open_questions"]),
                  ring=next((c for c in cards if c["progress"]), None), past=past, **hub)
