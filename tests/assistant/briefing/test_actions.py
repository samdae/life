"""What a member sets on the home and the briefing, as actions (life.assistant.briefing.actions): the
screen's routes and the chat run the same thing. The routes themselves are tested with the pages
(tests/tools/appkit/test_projects_web.py, tests/assistant/chat/test_chat_apps_web.py)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from life.assistant.briefing import hub
from life.core import actions
from life.core.actions import ActionError
from life.core.context import Ctx
from life.core.db import kv
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec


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


@pytest.fixture
def ctx(me_conn):
    return Ctx(me=me_conn, member_id=1)


def test_the_chat_is_offered_the_briefings_actions(ctx):
    listed = {row["key"]: row for row in actions.catalog(ctx)}
    for key in ("prefs.home", "coming.seen", "prefs.app_order"):
        assert key in listed and "screen_only" not in listed[key] and listed[key]["help"], key
    assert listed["prefs.home"]["params"]["value"]["choices"] == ["apps", "briefing"]


def test_the_first_screen_is_set_by_the_chat_as_by_the_screen(ctx, me_conn):
    card = actions.describe(ctx, "prefs.home", {"value": "briefing"})
    assert card["text"] == "life를 열면 브리핑부터 보이게 해요." and card["confirm"] == "card"
    assert card["url"] == "/settings#home"
    assert actions.run(ctx, "prefs.home", {"value": "briefing"}, source="chat") == {"ok": True, "value": "briefing"}
    assert kv.get(me_conn, hub.KV_HOME) == "briefing"
    with pytest.raises(ActionError) as refused:
        actions.describe(ctx, "prefs.home", {"value": "chat"})  # no card for a screen that is not there
    assert refused.value.status == 400


def test_a_coming_row_is_hidden_and_shown_again_by_its_key(ctx, me_conn):
    app = app_repo.create_app(me_conn, wedding())
    due = (ctx.today + timedelta(days=1)).isoformat()
    rid = app_repo.add_record(me_conn, app, {"title": "드레스 투어", "due": due, "status": "예정"}, "tasks")
    key = f"a{app}-r{rid}-{due}"
    assert actions.describe(ctx, "coming.seen", {"key": key, "date": due})["text"] == "'드레스 투어'을(를) 다가오는 일에서 숨겨요."
    assert actions.run(ctx, "coming.seen", {"key": key, "date": due}, source="chat") == {"ok": True}
    assert hub.gather(ctx)["coming"] == []
    again = actions.describe(ctx, "coming.seen", {"key": key, "date": due, "undo": True})
    assert again["text"] == "'드레스 투어'을(를) 다가오는 일에 다시 보여요."  # a hidden row is still found by its key
    actions.run(ctx, "coming.seen", {"key": key, "date": due, "undo": True})
    assert [r["title"] for r in hub.gather(ctx)["coming"]] == ["드레스 투어"]
    for bad in ({"key": "", "date": due}, {"key": "k" * 81, "date": due}, {"key": key, "date": "내일"}):
        with pytest.raises(ActionError) as refused:
            actions.run(ctx, "coming.seen", bad)
        assert refused.value.status == 400


def test_apps_moved_by_the_chat_go_first_and_the_rest_keep_their_order(ctx, me_conn):
    first = app_repo.create_app(me_conn, wedding())
    second = app_repo.create_app(me_conn, wedding("이사 준비"))
    dragged = [f"app{second}", "benefits", f"app{first}", "stocks"]
    assert actions.run(ctx, "prefs.app_order", {"order": dragged}) == {"ok": True}  # the screen names them all
    card = actions.describe(ctx, "prefs.app_order", {"order": ["stocks", f"app{first}"]})
    assert card["text"] == "홈의 앱을 이 순서로 놓아요: 주식칼럼, 결혼 준비"
    actions.run(ctx, "prefs.app_order", {"order": ["stocks", f"app{first}"]}, source="chat")
    assert json.loads(kv.get(me_conn, hub.KV_APP_ORDER)) == ["stocks", f"app{first}", f"app{second}", "benefits"]
    assert hub.app_order(me_conn) == ["stocks", f"app{first}", f"app{second}", "benefits"]
    for bad in (["<x>"], [3], ["a"] * 201):
        with pytest.raises(ActionError) as refused:
            actions.run(ctx, "prefs.app_order", {"order": bad})
        assert refused.value.status == 400
