"""설정 (life/assistant/settings): the page drawn from the sections every domain registers, and what this
domain's own sections show."""

from __future__ import annotations

from life.assistant.settings import views
from life.core import registry


def test_the_page_draws_each_domains_section_in_its_order(client):
    page = client.get("/settings").text
    assert 'data-page="settings"' in page and "<h1>설정</h1>" in page
    marks = ['id="me"', 'id="family"', 'id="theme"', 'id="assistant"', 'id="h-push"', 'id="account"', 'id="h-about"']
    places = [page.index(mark) for mark in marks]  # each is there
    assert places == sorted(places), list(zip(marks, places))
    orders = {s.key: s.order for s in registry.settings_sections()}
    assert (orders["me"], orders["family"], orders["theme"], orders["assistant"], orders["push"], orders["usage"],
            orders["account"], orders["about"]) == (10, 20, 40, 50, 60, 80, 120, 130)
    assert [s.key for s in registry.settings_sections()] == sorted(orders, key=lambda k: (orders[k], k))


def test_a_section_is_drawn_at_its_place_and_left_out_with_its_script_when_it_answers_none(client, monkeypatch):
    monkeypatch.setattr(registry, "_settings", dict(registry._settings))  # this test's own copy of the list
    asked, show = [], {"on": True}

    def context(ctx, request):
        asked.append((ctx.member_id, ctx.is_admin, request.url.path))
        return {} if show["on"] else None

    # a section of some domain: a partial found by name (here the life 정보 card once more) and a script
    registry.add_settings_section("scratch", 45, "_settings_about.html", context, script="profile.js")
    page = client.get("/settings").text
    assert page.count('<h2 id="h-about">') == 2
    assert page.index('id="theme"') < page.index('<h2 id="h-about">') < page.index('id="assistant"')
    assert page.count("/static/profile.js") == 1 and page.count("/static/settings.js") == 1
    assert asked == [(1, True, "/settings")]

    show["on"] = False  # not for this member
    page = client.get("/settings").text
    assert page.count('<h2 id="h-about">') == 1 and "/static/profile.js" not in page


def test_model_usage_says_which_model_runs_what(life_home, monkeypatch):
    from life.core.llm import models, usage

    usage.record(task="chat", tier="mid", model="gpt-6.1-terra", seconds=30, ok=True,
                 usage={"input": 12000, "output": 500})
    usage.record(task="build_screen", tier="smart", model="claude-opus-5-5", seconds=90, ok=True,
                 usage={"input": 20000, "output": 30000}, usd=0.68)

    def roles():
        return {row["key"]: (row["label"], row["role"]) for row in views.model_usage_view()}

    monkeypatch.setenv("LIFE_LLM_PROVIDER", "codex")
    monkeypatch.setenv("LIFE_CLAUDE_TASKS", "build,build_screen")
    assert roles() == {"codex": ("GPT", "호출의 100%"), "claude": ("Claude", "다른 곳이 실패할 때만 · 앱 만들기 먼저")}
    monkeypatch.setenv("LIFE_CLAUDE_TASKS", "")
    assert roles() == {"codex": ("GPT", "호출의 100%"), "claude": ("Claude", "쓰지 않음")}
    setups = models.load()
    setups["claude"].on, setups["claude"].weight, setups["codex"].weight = True, 20, 50
    setups["gemini"].on, setups["gemini"].weight = True, 30
    models.save(setups)
    assert roles() == {"codex": ("GPT", "호출의 50%"), "claude": ("Claude", "호출의 20%")}  # no Gemini run yet

    rows = {row["key"]: row for row in views.model_usage_view()}
    assert rows["claude"]["models"] == ["claude-opus-5-5"] and rows["claude"]["periods"][0]["calls"] == 1
    assert "ChatGPT 구독" in rows["codex"]["paid_by"] and "Claude API" in rows["claude"]["paid_by"]
    assert {row["key"]: row["role"] for row in views.model_setup_view()}["gemini"] == "호출의 30%"


def test_only_the_admin_gets_the_model_usage_card(client, me_conn):
    from life.core.llm import usage

    usage.record(task="chat", tier="mid", model="gpt-6.1-terra", seconds=30, ok=True,
                 usage={"input": 12000, "output": 500})
    page = client.get("/settings").text
    assert 'id="usage"' in page and 'id="models"' in page and 'data-model-provider="gemini"' in page
    me_conn.execute("UPDATE members SET role='member' WHERE id=1")  # the same person, no longer the admin
    me_conn.commit()
    page = client.get("/settings").text
    assert 'id="usage"' not in page and 'id="models"' not in page
