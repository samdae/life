"""설정: the action this domain owns (life/assistant/settings/actions.py), done through its address as the
screen's buttons do and through life.core.actions as the chat does."""

from __future__ import annotations

import pytest

from life.assistant.settings import actions as settings_actions
from life.core import actions
from life.core.actions import ActionError
from life.core.context import Ctx
from life.core.db import kv
from life.core.web.server import KV_THEME

from tests.support.web import has_tag, XLIFE

CHOOSE = "화면 테마는 시스템, 밝게, 어둡게 중에서 골라 주세요."


def test_the_theme_is_set_by_the_screen_and_by_the_chat(client, me_conn):
    r = client.post("/api/prefs/theme", json={"value": "dark"}, headers=XLIFE)
    assert (r.status_code, r.json()) == (200, {"ok": True, "value": "dark"})
    assert kv.get(me_conn, KV_THEME) == "dark"
    assert 'data-theme="dark"' in client.get("/settings").text

    ctx = Ctx(me=me_conn, member_id=1)
    about = actions.describe(ctx, "prefs.theme", {"value": "light"})
    assert about["label"] == "화면 테마 바꾸기" and about["text"] == "화면 테마를 '밝게'로 바꿔요."
    assert about["confirm"] == "card" and kv.get(me_conn, KV_THEME) == "dark"  # the card does nothing yet
    assert actions.run(ctx, "prefs.theme", {"value": "light"}, source="chat") == {"ok": True, "value": "light"}
    assert kv.get(me_conn, KV_THEME) == "light"
    page = client.get("/settings").text
    assert 'data-theme="light"' in page and has_tag(page, "input", name="theme", value="light", checked=True)

    assert "휴대폰 설정" in actions.describe(ctx, "prefs.theme", {"value": "system"})["text"]
    assert actions.run(ctx, "prefs.theme", {"value": "system"}, source="chat")["value"] == "system"
    assert has_tag(client.get("/settings").text, "input", name="theme", value="system", checked=True)


def test_a_theme_that_is_none_of_the_three_is_refused(client, me_conn):
    for body in ({"value": "blue"}, {"value": ""}, {"value": 3}, {"value": ["dark"]}, {"value": " dark "}, {}, None, ["dark"]):
        r = client.post("/api/prefs/theme", json=body, headers=XLIFE)
        assert (r.status_code, r.json()) == (400, {"error": CHOOSE}), body
    ctx = Ctx(me=me_conn, member_id=1)
    for args in ({"value": "blue"}, {"value": 3}, {}, {"value": "dark", "more": 1}):
        with pytest.raises(ActionError) as caught:
            actions.run(ctx, "prefs.theme", args, source="chat")
        assert caught.value.status == 400, args
        with pytest.raises(ActionError):
            actions.describe(ctx, "prefs.theme", args)
    with pytest.raises(ActionError) as caught:  # the function itself does not trust its caller
        settings_actions.set_theme(ctx, "blue")
    assert (caught.value.status, caught.value.message) == (400, CHOOSE)
    assert kv.get(me_conn, KV_THEME) is None


def test_the_chat_is_offered_the_theme_with_its_three_choices(me_conn):
    row = next(r for r in actions.catalog(Ctx(me=me_conn, member_id=1)) if r["key"] == "prefs.theme")
    assert row["label"] == "화면 테마 바꾸기" and row["confirm"] == "card" and row["help"]
    assert row["params"]["value"]["choices"] == ["system", "light", "dark"] and row["params"]["value"]["required"]
    assert "screen_only" not in row


def test_ai_models_are_set_by_the_screen_and_by_the_chat(client, me_conn):
    from life.core.llm import models

    r = client.post("/api/settings/models", json={"provider": "gemini", "on": True, "weight": 30,
                                                   "high_model": "gemini-4-carbon-high"}, headers=XLIFE)
    assert r.status_code == 200 and r.json()["models"]["high"] == ["gemini-4-carbon-high", ""]
    setups = models.load()
    assert setups["gemini"].on and setups["gemini"].weight == 30

    ctx = Ctx(me=me_conn, member_id=1, is_admin=True)
    said = actions.describe(ctx, "models.set", {"provider": "claude", "on": True, "weight": 20})["text"]
    assert said == "AI 모델 Claude: 켜요, 비율 20"
    actions.run(ctx, "models.set", {"provider": "claude", "on": True, "weight": 20,
                                    "normal_effort": "medium"}, source="chat")
    assert models.load()["claude"].model("normal") == ("claude-sonnet-5-5", "medium")
    assert actions.run(ctx, "models.even", {}, source="chat")["weights"] == {"codex": 33, "claude": 33, "gemini": 33}

    with pytest.raises(ActionError, match="생각 깊이"):
        actions.run(ctx, "models.set", {"provider": "gemini", "high_effort": "high"})
    with pytest.raises(ActionError, match="모델 이름"):
        actions.run(ctx, "models.set", {"provider": "codex", "high_model": "bad name!"})
    for key in ("claude", "gemini"):
        actions.run(ctx, "models.set", {"provider": key, "on": False})
    with pytest.raises(ActionError, match="하나는"):
        actions.run(ctx, "models.set", {"provider": "codex", "on": False})
    r = client.post("/api/settings/models", json={"even": True}, headers=XLIFE)
    assert r.json()["weights"] == {"codex": 100}


def test_only_the_admin_sets_ai_models(me_conn):
    with pytest.raises(ActionError, match="관리자"):
        actions.run(Ctx(me=me_conn, member_id=1, is_admin=False), "models.set", {"provider": "codex", "weight": 5})
