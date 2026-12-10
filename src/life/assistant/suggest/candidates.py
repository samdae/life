"""먼저 말 거는 비서: what code finds to bring up, before the model looks (no model call here).

Two kinds come from code: a shared app another member made lately (shared_app) and news on the
member's interests (interest_news, news.py). The third, a new app idea, is the model's (pick.py).
Benefits not looked at and apps not used lately are not here: they are the briefing's (nudge.py).

docs/impl/43-assistant-suggest.md
"""

from __future__ import annotations

from datetime import date

from life.assistant.suggest import news, repo, util
from life.core import family as family_repo
from life.core.db import util as db_util
from life.tools.appkit import repo as app_repo

SHARED_APP_DAYS = 14


def shared_apps(conn, today: date, member: int | None) -> list[dict]:
    """Apps another member made for the family in the last SHARED_APP_DAYS."""
    out = []
    names = {m["id"]: m["name"] for m in family_repo.list_members(conn)}
    for app in app_repo.list_apps(conn, status="active"):
        if not app.get("shared") or app.get("owner_id") == member:
            continue
        age = util.days_since(app.get("created_at"), today)
        if age is None or age > SHARED_APP_DAYS:
            continue
        who = names.get(app.get("owner_id"), "가족")
        out.append({"kind": "shared_app", "topic": f"shared:{app['id']}", "url": f"/apps/{app['id']}",
                    "title": f"{who}님이 만든 '{app['name']}' 앱이 있어요",
                    "body": f"{who}님이 가족과 같이 쓰려고 '{app['name']}' 앱을 만들었어요. 한번 열어 보세요.",
                    "facts": f"{who}님이 {age}일 전에 '{app['name']}' 앱을 만들어 가족과 같이 쓰기로 함",
                    "score": 0.7})
    return out


def gather(conn, today: date, kinds: list[str]) -> list[dict]:
    """The candidates of the kinds asked for (a name that is no kind brings nothing), without the
    topics that rest: dismissed in the last 30 days, brought up in the last 7, a shared app told once."""
    member = db_util.member_of(conn)
    found: list[dict] = []
    if "shared_app" in kinds:
        found += shared_apps(conn, today, member)
    if "interest_news" in kinds:
        skip_first = repo.muted_topics(conn, today) | repo.recent_topics(conn, today)
        found += [c for c in news.interest_news(conn, today) if c["topic"] not in skip_first]
    skip = repo.muted_topics(conn, today) | repo.recent_topics(conn, today)
    ever = repo.ever_topics(conn)
    out = []
    for c in found:
        if c["topic"] in skip:
            continue
        if c["kind"] == "shared_app" and c["topic"] in ever:
            continue  # told once is enough
        out.append(c)
    return out
