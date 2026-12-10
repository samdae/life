"""Looking at a page changes nothing.

The shell (app.js) fetches a page again whenever the member's data changed (life.core.web.live
watches the database files) and fetches a page a moment before its link is clicked. A GET that
wrote would make an open page refresh itself for ever, and would count as seen what nobody saw.
What a page has to note about being looked at, it posts from its script once it is on screen.
docs/impl/00-ground-rules.md, docs/impl/12-core-web.md"""

from __future__ import annotations

from datetime import timedelta

import pytest

from life.assistant.chat import repo as chat_repo
from life.assistant.suggest import nudge
from life.core.config import today_local
from life.core.db.conn import OWNER_ID
from life.core.web import live
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

PAGES = ["/", "/apps", "/briefing", "/benefits", "/questions", "/profile", "/ask", "/filtered", "/wallet",
         "/settings", "/settings/ui", "/stocks/ticker",
         # the chat still marks the assistant's messages as seen while it is being read
         pytest.param("/chat", marks=pytest.mark.xfail(strict=True, reason="GET /chat marks nudges seen"))]


def _field(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


@pytest.fixture
def lived_in(me_conn, seeded_briefing):
    """A home with something of everything a page might want to mark: a briefing, an app with a task
    that is due, a finished chat turn, a message of the assistant nobody has seen."""
    today = today_local()
    app_id = app_repo.create_app(me_conn, validate_spec({
        "name": "결혼 준비", "icon": "💍", "description": "일정과 할 일", "color": "pink", "keywords": [],
        "collections": [{"key": "tasks", "label": "할 일", "single": False, "fields": [
            _field("title", "할 일", "text", required=True), _field("due", "언제까지", "date"),
            _field("status", "상태", "choice", options=["예정", "완료"])]}],
        "links": [],
    }))
    app_repo.add_record(me_conn, app_id, {"title": "드레스 투어", "due": (today + timedelta(days=1)).isoformat(),
                                          "status": "예정"}, "tasks")
    turn_id = chat_repo.create_chat_turn(me_conn, "안녕")
    chat_repo.claim_next_chat_turn(me_conn)
    chat_repo.finish_chat_turn(me_conn, turn_id, reply={
        "reply": "안녕하세요.", "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
        "build": None, "build_error": None, "build_questions": None, "finish": None, "finish_error": None})
    nudge._save(me_conn, day=today.isoformat(), kind="bundle", intro="찾아온 게 있어요.", items=[
        {"kind": "app_idea", "topic": "app:장보기", "title": "장보기 앱 만들어 드릴까요?", "body": "자주 사는 걸 기억해요.",
         "why": "장보기를 두 번 부탁하셔서", "say": "장보기 앱 만들어줘", "score": 0.8}])
    return {"app_id": app_id, "item_id": seeded_briefing["item_id"]}


@pytest.fixture
def watch(life_home):
    w = live.Watch(OWNER_ID)
    yield w
    w.close()


def _reads(client, watch, path: str) -> bool:
    """GET the page; True when no database changed by it."""
    watch.look()
    response = client.get(path)
    assert response.status_code == 200, path
    return not watch.look()


@pytest.mark.parametrize("path", PAGES)
def test_looking_at_a_page_changes_nothing(client, lived_in, watch, path):
    assert _reads(client, watch, path), f"GET {path} wrote to a database"
    assert _reads(client, watch, path), f"GET {path} wrote to a database the second time"


def test_looking_at_an_app_or_an_item_changes_nothing(client, lived_in, watch):
    for path in (f"/apps/{lived_in['app_id']}", f"/items/{lived_in['item_id']}",
                 f"/apps/{lived_in['app_id']}/benefits"):
        assert _reads(client, watch, path), f"GET {path} wrote to a database"


def test_the_watch_does_see_a_write(client, lived_in, watch, me_conn):
    """The check above can fail: a write through another connection is seen."""
    watch.look()
    app_repo.add_record(me_conn, lived_in["app_id"], {"title": "부케", "status": "예정"}, "tasks")
    assert watch.look()
