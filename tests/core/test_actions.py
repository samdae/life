"""life.core.actions: one function for the screen and the chat, with the same checks."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from life.core import actions, events
from life.core.actions import ActionError, Param


@pytest.fixture
def scratch_actions(monkeypatch):
    """A registry of its own for the test: the real actions stay as they are."""
    monkeypatch.setattr(actions, "_actions", {})


def ctx(member_id=1, is_admin=False):
    return SimpleNamespace(member_id=member_id, is_admin=is_admin, me=None)


def test_run_calls_the_function_with_checked_arguments(scratch_actions):
    seen = []

    @actions.action("note.add", label="메모 적기",
                    params={"text": Param("str", "적을 말"), "pin": Param("bool", required=False)})
    def add(c, text, pin=False):
        seen.append((c.member_id, text, pin))
        return {"ok": True}

    assert actions.run(ctx(2), "note.add", {"text": "  장보기  "}) == {"ok": True}
    assert seen == [(2, "장보기", False)]
    assert add(ctx(3), "바로", True) == {"ok": True}  # the function is still a plain function


@pytest.mark.parametrize("args", [None, {}, {"text": 3}, {"text": "x", "other": 1}, {"text": None}, ["text"]])
def test_wrong_arguments_are_refused(scratch_actions, args):
    @actions.action("note.add", label="메모 적기", params={"text": Param("str")})
    def add(c, text):  # pragma: no cover - never reached
        raise AssertionError

    with pytest.raises(ActionError) as caught:
        actions.run(ctx(), "note.add", args)
    assert caught.value.status == 400


def test_types_and_choices(scratch_actions):
    @actions.action("t.all", label="t", params={
        "n": Param("int"), "x": Param("number"), "on": Param("bool"), "day": Param("date"),
        "rows": Param("list"), "obj": Param("object"), "how": Param("str", choices=("a", "b"))})
    def fn(c, **kwargs):
        return kwargs

    good = {"n": 1, "x": 1.5, "on": True, "day": "2026-12-10", "rows": [1], "obj": {"k": 1}, "how": "a"}
    assert actions.run(ctx(), "t.all", good) == good
    for name, bad in (("n", True), ("n", "1"), ("x", "1.5"), ("on", 1), ("day", "12/10"), ("day", 20261210),
                      ("rows", {}), ("obj", []), ("how", "c")):
        with pytest.raises(ActionError):
            actions.run(ctx(), "t.all", {**good, name: bad})


def test_unknown_action_and_admin_only(scratch_actions):
    @actions.action("family.reset", label="비밀번호 다시 정하기", admin_only=True)
    def reset(c):
        return "done"

    with pytest.raises(ActionError) as caught:
        actions.run(ctx(), "nope")
    assert caught.value.status == 404
    with pytest.raises(ActionError) as caught:
        actions.run(ctx(is_admin=False), "family.reset")
    assert caught.value.status == 403
    assert actions.run(ctx(is_admin=True), "family.reset") == "done"


def test_type_name_needs_the_name_typed(scratch_actions):
    gone = []

    @actions.action("app.purge", label="앱 완전히 지우기", confirm="type_name",
                    params={"app_id": Param("int")}, confirm_name=lambda c, a: "가계부",
                    describe=lambda c, a: "가계부와 기록 12개를 완전히 지워요.")
    def purge(c, app_id):
        gone.append(app_id)

    for typed in (None, "", "가계", 3):
        with pytest.raises(ActionError) as caught:
            actions.run(ctx(), "app.purge", {"app_id": 4}, typed=typed)
        assert caught.value.status == 400
    assert gone == []
    actions.run(ctx(), "app.purge", {"app_id": 4}, typed=" 가계부 ")
    assert gone == [4]
    card = actions.describe(ctx(), "app.purge", {"app_id": 4})
    assert card == {"key": "app.purge", "label": "앱 완전히 지우기", "args": {"app_id": 4}, "confirm": "type_name",
                    "text": "가계부와 기록 12개를 완전히 지워요.", "type": "가계부"}


def test_type_name_without_a_name_is_a_mistake_at_import():
    with pytest.raises(ValueError):
        actions.action("x.y", label="x", confirm="type_name")
    with pytest.raises(ValueError):
        actions.action("x.y", label="x", confirm="maybe")
    with pytest.raises(ValueError):
        actions.action("x.y", label="x", params={"a": Param("text")})


def test_secret_and_screen_only_actions_never_run_from_the_chat(scratch_actions):
    ran = []

    @actions.action("app.account.set", label="앱 계정 넣기", secret=True, where="/apps/3",
                    params={"app_id": Param("int"), "password": Param("str")})
    def set_account(c, app_id, password):
        ran.append("account")

    @actions.action("push.subscribe", label="알림 켜기", chat=False, where=lambda c, a: "/settings#push")
    def subscribe(c):
        ran.append("push")

    for key, args in (("app.account.set", {"app_id": 3, "password": "x"}), ("push.subscribe", {})):
        with pytest.raises(ActionError) as caught:
            actions.run(ctx(), key, args, source="chat")
        assert caught.value.status == 403
    assert ran == []
    actions.run(ctx(), "push.subscribe")           # the screen still does it
    assert ran == ["push"]

    rows = {row["key"]: row for row in actions.catalog(ctx())}
    assert rows["app.account.set"]["screen_only"] and rows["app.account.set"]["params"] == {}
    assert rows["push.subscribe"]["screen_only"]
    assert actions.describe(ctx(), "push.subscribe")["url"] == "/settings#push"
    assert actions.describe(ctx(), "app.account.set", {"app_id": 3, "password": "x"})["url"] == "/apps/3"


def test_catalog_lists_what_the_member_may_do(scratch_actions):
    @actions.action("b.member", label="누구나", help="아무 때나", params={"n": Param("int", "몇 번", choices=(1, 2))})
    def member(c, n):
        return n

    @actions.action("a.admin", label="관리자만", admin_only=True, confirm="none")
    def admin(c):
        return None

    assert [row["key"] for row in actions.catalog(ctx())] == ["b.member"]
    assert [row["key"] for row in actions.catalog(ctx(is_admin=True))] == ["a.admin", "b.member"]
    assert [row["key"] for row in actions.catalog()] == ["a.admin", "b.member"]
    row = actions.catalog(ctx())[0]
    assert row == {"key": "b.member", "label": "누구나", "confirm": "card", "help": "아무 때나",
                   "params": {"n": {"type": "int", "description": "몇 번", "required": True, "choices": [1, 2]}}}


def test_a_refusal_from_the_function_passes_through_and_tells_nobody(scratch_actions):
    heard = []
    stop = events.on("action", heard.append)
    try:
        @actions.action("app.finish", label="앱 마무리", params={"app_id": Param("int")})
        def finish(c, app_id):
            if app_id != 1:
                raise ActionError(403, "만든 사람만 할 수 있어요.")
            return {"finished": app_id}

        with pytest.raises(ActionError) as caught:
            actions.run(ctx(), "app.finish", {"app_id": 2})
        assert (caught.value.status, caught.value.message) == (403, "만든 사람만 할 수 있어요.")
        assert heard == []
        assert actions.run(ctx(5), "app.finish", {"app_id": 1}) == {"finished": 1}
        assert [(e.kind, e.member_id, e.data) for e in heard] == [("action", 5, {"key": "app.finish"})]
    finally:
        stop()


def test_the_generic_route_runs_an_action_for_the_member(scratch_actions, client):
    from tests.support.web import XLIFE

    seen = []

    @actions.action("note.add", label="메모 적기", params={"text": Param("str")})
    def add(c, text):
        if text == "안돼":
            raise ActionError(409, "지금은 안 돼요.")
        seen.append((c.member_id, c.is_admin, text))
        return {"id": 7}

    @actions.action("note.wipe", label="메모 다 지우기", confirm="type_name", confirm_name=lambda c, a: "메모")
    def wipe(c):
        seen.append("wiped")

    ok = client.post("/api/actions/note.add", json={"args": {"text": "장보기"}}, headers=XLIFE)
    assert ok.status_code == 200 and ok.json() == {"ok": True, "result": {"id": 7}}
    assert seen == [(1, True, "장보기")]
    assert client.post("/api/actions/note.add", json={"args": {"text": "장보기"}}).status_code == 403  # no X-Life
    for body, status, error in (({"args": {"text": "안돼"}}, 409, "지금은 안 돼요."),
                                ({"args": {"words": "x"}}, 400, "요청 내용을 확인해 주세요."),
                                ({"args": ["x"]}, 400, "요청 내용을 확인해 주세요."),
                                (None, 400, "요청 내용을 확인해 주세요.")):
        refused = client.post("/api/actions/note.add", json=body, headers=XLIFE)
        assert (refused.status_code, refused.json()) == (status, {"error": error})
    assert client.post("/api/actions/nope", json={}, headers=XLIFE).status_code == 404
    assert client.post("/api/actions/note.wipe", json={"typed": "메"}, headers=XLIFE).status_code == 400
    assert client.post("/api/actions/note.wipe", json={"typed": "메모"}, headers=XLIFE).json() == {"ok": True, "result": None}
    assert seen[-1] == "wiped"


def test_a_domain_stylesheet_is_linked_on_every_page(client, monkeypatch):
    from life.core.web import server

    monkeypatch.setattr(server, "_stylesheets", [])
    server.add_stylesheet("life-ui.css")       # any file that exists
    server.add_stylesheet("life-ui.css")
    page = client.get("/settings").text
    assert page.count('<link rel="stylesheet" href="/static/life-ui.css?v=') == 2   # the kit's own link and this one
