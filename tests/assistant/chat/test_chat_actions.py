"""The chat and life.core.actions: the model picks an action, the turn keeps a card, applying runs it.

Every action here is registered by the test in a registry of its own; the real ones stay as they are."""

from __future__ import annotations

import json

import pytest

from life import boot
from life.assistant.chat import cards, chat
from life.assistant.chat import repo as chat_repo
from life.core import actions
from life.core import family as family_repo
from life.core.actions import ActionError, Param
from life.core.db.conn import connect_member
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import load_schema
from life.core.profile import repo as profile_repo

from tests.assistant.chat.helpers import answer, run_turn, value
from tests.support.web import has_tag, XLIFE


@pytest.fixture
def ran(monkeypatch):
    """A registry with three actions of the test's own; returns what they did, in order."""
    boot.load()  # every domain registers into the real registry first, never into the scratch one
    monkeypatch.setattr(actions, "_actions", {})
    done = []

    @actions.action("app.archive", label="앱 보관하기", help="앱을 보관해 달라고 할 때",
                    params={"app_id": Param("int", "보관할 앱 번호"),
                            "why": Param("str", "까닭", required=False, choices=("끝남", "안 씀"))},
                    describe=lambda ctx, a: f"{a['app_id']}번 앱을 보관해요.")
    def archive(ctx, app_id, why=None):
        if app_id == 404:
            raise ActionError(404, "그 앱을 찾을 수 없어요.")
        done.append(("archive", ctx.member_id, app_id))
        return {"ok": True}

    @actions.action("app.purge", label="앱 완전히 지우기", confirm="type_name", params={"app_id": Param("int")},
                    describe=lambda ctx, a: "가계부와 기록 12건을 완전히 지워요.", confirm_name=lambda ctx, a: "가계부")
    def purge(ctx, app_id):
        done.append(("purge", ctx.member_id, app_id))

    @actions.action("family.invite", label="가족 초대하기", admin_only=True, params={"name": Param("str", "이름")})
    def invite(ctx, name):
        done.append(("invite", ctx.member_id, name))

    @actions.action("app.account.set", label="앱 계정 넣기", secret=True, where="/apps",
                    params={"app_id": Param("int"), "password": Param("str")})
    def set_account(ctx, app_id, password):
        done.append(("account", ctx.member_id, app_id))

    @actions.action("push.subscribe", label="알림 켜기", chat=False, describe=lambda ctx, a: "이 기기에서 알림을 받아요.",
                    where=lambda ctx, a: "/settings#push")
    def subscribe(ctx):
        done.append(("push", ctx.member_id))

    return done


def pick(key, **args) -> dict:
    return {"key": key, "args_json": json.dumps(args, ensure_ascii=False)}


def apply(me_conn, turn_id, *ticks, **over):
    return chat.apply_turn(me_conn, turn_id, **{"field_keys": [], "question_ids": [], "record_indexes": [],
                                               "build": False, "actions": list(ticks), **over})


ARCHIVE_CARD = {"key": "app.archive", "label": "앱 보관하기", "args": {"app_id": 3}, "confirm": "card",
                "text": "3번 앱을 보관해요."}


def test_a_pick_becomes_a_card_and_nothing_runs_before_it_is_applied(me_conn, ran):
    fp = FakeProvider({"chat": answer(reply="아래에서 확인해 주세요.", actions=[pick("app.archive", app_id=3)])})
    got = run_turn(me_conn, "가계부 앱 보관해줘", fp)
    assert got["status"] == "done" and got["reply"]["actions"] == [ARCHIVE_CARD]
    assert got["reply"]["action_errors"] == [] and ran == []
    prompt = fp.calls[0]["prompt"]
    assert "- app.archive: 앱 보관하기 | 값: app_id (정수): 보관할 앱 번호; why (글자, 다음 중 하나: 끝남 / 안 씀, " \
           "없어도 됨): 까닭 | 앱을 보관해 달라고 할 때" in prompt
    assert "- app.purge: 앱 완전히 지우기 | 값: app_id (정수)" in prompt
    assert "{{" not in prompt
    # a reply scripted without the field still passes, and a turn without picks has no cards
    plain = run_turn(me_conn, "안녕", FakeProvider({"chat": answer()}))
    assert plain["status"] == "done" and plain["reply"]["actions"] == []


def test_a_bad_pick_is_dropped_and_at_most_three_are_kept(me_conn, ran):
    fp = FakeProvider({"chat": answer(actions=[
        pick("app.nothing", app_id=3),                       # no such action: left out without a word
        pick("app.archive", app_id="3"),                     # a wrong type
        pick("app.archive", app_id=3, color="red"),          # an argument it does not have
        pick("app.archive", app_id=3, why="그냥"),            # not one of the choices
        {"key": "app.archive", "args_json": "[3]"},          # not an object
        pick("app.archive", app_id=404),                     # a card: whether there is such an app is the action's to say
        pick("app.archive", app_id=3), pick("app.archive", app_id=3),  # the same one twice: once
        pick("app.archive", app_id=4), pick("app.archive", app_id=5), pick("app.archive", app_id=6)])})
    got = run_turn(me_conn, "앱 여러 개 보관해줘", fp)["reply"]
    assert [c["args"]["app_id"] for c in got["actions"]] == [404, 3, 4]  # three at most
    assert got["action_errors"] == ["요청 내용을 확인해 주세요."]
    assert ran == []


def test_a_pick_the_action_itself_refuses_is_dropped_with_its_reason(me_conn, ran):
    @actions.action("app.rename", label="앱 이름 바꾸기", params={"app_id": Param("int")},
                    describe=lambda ctx, a: (_ for _ in ()).throw(ActionError(404, "그 앱을 찾을 수 없어요.")))
    def rename(ctx, app_id):  # pragma: no cover - never reached
        raise AssertionError

    @actions.action("app.broken", label="고장난 일", describe=lambda ctx, a: 1 / 0)
    def broken(ctx):  # pragma: no cover - never reached
        raise AssertionError

    fp = FakeProvider({"chat": answer(actions=[pick("app.rename", app_id=9), pick("app.broken"),
                                               pick("app.archive", app_id=3)])})
    got = run_turn(me_conn, "9번 앱 이름 바꿔줘", fp)["reply"]
    assert got["actions"] == [ARCHIVE_CARD]  # one card's fault does not take the turn with it
    assert got["action_errors"] == ["그 앱을 찾을 수 없어요.", cards.FAILED]


def test_applying_runs_the_action_once_with_source_chat(me_conn, ran, monkeypatch):
    seen = []
    real = actions.run

    def spy(ctx, key, args=None, **kwargs):
        seen.append((key, args, kwargs))
        return real(ctx, key, args, **kwargs)

    monkeypatch.setattr(actions, "run", spy)
    fp = FakeProvider({"chat": answer(actions=[pick("app.archive", app_id=3), pick("app.archive", app_id=4)],
                                      values=[value("region_sido", "경기도", "경기도에 살아")])})
    got = run_turn(me_conn, "경기도에 살아. 3번이랑 4번 앱 보관해줘", fp)
    assert ran == [] and seen == []
    out = apply(me_conn, got["id"], {"index": 0, "typed": None}, field_keys=["region_sido"])
    assert out["actions"] == [{"index": 0, "key": "app.archive", "label": "앱 보관하기", "ok": True}]
    assert ran == [("archive", 1, 3)]  # the unticked card did not run
    assert seen == [("app.archive", {"app_id": 3}, {"typed": None, "source": "chat"})]
    assert out["saved"] == 1 and profile_repo.get_profile(me_conn)["region_sido"] == "경기도"
    assert chat_repo.get_chat_turn(me_conn, got["id"])["applied"]["actions"] == out["actions"]
    with pytest.raises(chat.ChatStateError):
        apply(me_conn, got["id"], {"index": 0, "typed": None})
    assert ran == [("archive", 1, 3)]  # once


def test_a_refused_card_says_why_and_does_not_undo_the_rest(me_conn, ran):
    fp = FakeProvider({"chat": answer(actions=[pick("app.archive", app_id=404), pick("app.archive", app_id=3)],
                                      values=[value("region_sido", "경기도", "경기도에 살아")])})
    got = run_turn(me_conn, "경기도에 살아. 앱 두 개 보관해줘", fp)
    out = apply(me_conn, got["id"], {"index": 0, "typed": None}, {"index": 1, "typed": None}, {"index": 7, "typed": None},
                field_keys=["region_sido"])
    assert out["actions"] == [
        {"index": 0, "key": "app.archive", "label": "앱 보관하기", "ok": False, "error": "그 앱을 찾을 수 없어요."},
        {"index": 1, "key": "app.archive", "label": "앱 보관하기", "ok": True}]
    assert ran == [("archive", 1, 3)] and out["saved"] == 1
    assert chat_repo.get_chat_turn(me_conn, got["id"])["applied"]["fields"] == ["region_sido"]


def test_a_type_name_card_runs_only_with_the_name_typed(me_conn, ran):
    fp = FakeProvider({"chat": answer(actions=[pick("app.purge", app_id=3)])})
    got = run_turn(me_conn, "가계부 완전히 지워줘", fp)
    card = got["reply"]["actions"][0]
    assert card == {"key": "app.purge", "label": "앱 완전히 지우기", "args": {"app_id": 3}, "confirm": "type_name",
                    "text": "가계부와 기록 12건을 완전히 지워요.", "type": "가계부"}
    out = apply(me_conn, got["id"], {"index": 0, "typed": "가계"})
    assert out["actions"] == [{"index": 0, "key": "app.purge", "label": "앱 완전히 지우기", "ok": False,
                               "error": "이름을 그대로 적어 주세요."}]
    assert ran == []
    for typed in (None, ""):
        again = run_turn(me_conn, "가계부 완전히 지워줘", fp)
        assert apply(me_conn, again["id"], {"index": 0, "typed": typed})["actions"][0]["ok"] is False
    assert ran == []
    named = run_turn(me_conn, "가계부 완전히 지워줘", fp)
    assert apply(me_conn, named["id"], {"index": 0, "typed": " 가계부 "})["actions"][0]["ok"] is True
    assert ran == [("purge", 1, 3)]


def test_a_secret_action_is_only_ever_a_link(me_conn, ran):
    fp = FakeProvider({"chat": answer(actions=[pick("app.account.set", app_id=3, password="hunter2"),
                                               pick("push.subscribe")])})
    got = run_turn(me_conn, "캠핑 앱 계정 비밀번호는 hunter2야. 알림도 켜줘", fp)
    prompt = fp.calls[0]["prompt"]
    assert "- app.account.set: 앱 계정 넣기 | 화면에서만" in prompt and "- push.subscribe: 알림 켜기 | 화면에서만" in prompt
    assert "password" not in prompt.split("## 그 밖에 할 수 있는 일")[1].split("## 앞 대화")[0]  # no arguments listed
    assert got["reply"]["actions"] == [
        {"key": "app.account.set", "label": "앱 계정 넣기", "args": {}, "confirm": "card", "text": "앱 계정 넣기",
         "url": "/apps", "screen_only": True},
        {"key": "push.subscribe", "label": "알림 켜기", "args": {}, "confirm": "card", "text": "이 기기에서 알림을 받아요.",
         "url": "/settings#push", "screen_only": True}]
    assert "hunter2" not in json.dumps(got["reply"]["actions"], ensure_ascii=False)  # what the model sent is not kept
    out = apply(me_conn, got["id"], {"index": 0, "typed": None}, {"index": 1, "typed": None})  # ticked by a forged request
    assert [(r["ok"], r["error"]) for r in out["actions"]] == [(False, cards.SCREEN_ONLY)] * 2
    assert ran == []


def test_a_screen_only_action_without_a_screen_is_left_out(me_conn, ran):
    @actions.action("device.pair", label="기기 잇기", chat=False)
    def pair(ctx):  # pragma: no cover - never reached
        raise AssertionError

    got = run_turn(me_conn, "기기 이어줘", FakeProvider({"chat": answer(actions=[pick("device.pair")])}))
    assert got["reply"]["actions"] == [] and got["reply"]["action_errors"] == [cards.SCREEN_ONLY]


def test_an_admin_only_action_is_not_offered_to_a_member(me_conn, ran):
    wife = family_repo.add_member(me_conn, "아내")
    reply = answer(actions=[pick("family.invite", name="어머니"), pick("app.archive", app_id=3)])
    hers = FakeProvider({"chat": reply})
    turn_id = chat.submit_message("어머니 초대해줘", wife)
    assert chat.process_next(hers) is True
    her = connect_member(wife)
    try:
        got = chat_repo.get_chat_turn(her, turn_id)
        assert "family.invite" not in hers.calls[0]["prompt"] and "app.archive" in hers.calls[0]["prompt"]
        assert got["reply"]["actions"] == [ARCHIVE_CARD]
        assert got["reply"]["action_errors"] == ["관리자만 할 수 있어요."]
        assert apply(her, turn_id, {"index": 0, "typed": None})["actions"][0]["ok"] is True
    finally:
        her.close()
    assert ran == [("archive", wife, 3)]  # as herself

    mine = FakeProvider({"chat": reply})
    got = run_turn(me_conn, "어머니 초대해줘", mine)
    assert "- family.invite: 가족 초대하기 | 값: name (글자): 이름" in mine.calls[0]["prompt"]
    assert [c["key"] for c in got["reply"]["actions"]] == ["family.invite", "app.archive"]
    apply(me_conn, got["id"], {"index": 0, "typed": None})
    assert ran[-1] == ("invite", 1, "어머니")


def test_the_schema_asks_for_every_key_and_a_reply_without_actions_is_no_reply(me_conn, ran):
    schema = load_schema("chat")
    assert "actions" in schema["required"] and sorted(schema["required"]) == sorted(schema["properties"])
    old = answer()
    del old["actions"]  # as a model answered before the key was there
    first = chat_repo.create_chat_turn(me_conn, "안녕")
    assert chat.process_next(FakeProvider({"chat": old})) is True
    assert chat_repo.get_chat_turn(me_conn, first)["status"] == "error"  # a model must give every key
    second = chat_repo.create_chat_turn(me_conn, "3번 앱 보관해줘")
    assert chat.process_next(FakeProvider({"chat": answer(actions=[pick("app.archive", app_id=3)])})) is True
    assert chat_repo.get_chat_turn(me_conn, second)["reply"]["actions"] == [ARCHIVE_CARD]


# --- the page and the API ---------------------------------------------------------------------------


def test_the_page_draws_the_cards_and_the_api_applies_them(client, me_conn, ran):
    fp = FakeProvider({"chat": answer(reply="아래에서 확인해 주세요.", actions=[
        pick("app.purge", app_id=3), pick("push.subscribe"), pick("app.archive", app_id=404)])})
    turn_id = run_turn(me_conn, "가계부 지워줘. 알림도 켜줘. 404번 앱은 보관해줘", fp)["id"]
    page = client.get("/chat").text
    assert has_tag(page, "input", data_kind="action", value="0") and has_tag(page, "input", data_kind="action", value="2")
    assert not has_tag(page, "input", data_kind="action", value="1")  # the screen-only one has no tick
    assert 'data-action-typed="0" data-type-name="가계부"' in page and "가계부와 기록 12건을 완전히 지워요." in page
    assert '<a class="btn" href="/settings#push">화면에서 하기</a>' in page and "이 기기에서 알림을 받아요." in page
    assert ">적용</button>" in page and "고른 것만 적용돼요" in page

    for bad in ({"actions": "0"}, {"actions": [0]}, {"actions": [{"index": "0"}]}, {"actions": [{"index": True}]},
                {"actions": [{"index": 0, "typed": 3}]}):
        assert client.post(f"/api/chat/{turn_id}/apply", json=bad, headers=XLIFE).status_code == 400
    assert ran == []
    r = client.post(f"/api/chat/{turn_id}/apply", headers=XLIFE,
                    json={"actions": [{"index": 0, "typed": "가계부"}, {"index": 2}]})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert [(a["index"], a["ok"]) for a in r.json()["actions"]] == [(0, True), (2, False)]
    assert ran == [("purge", 1, 3)]
    page = client.get("/chat").text
    assert "data-apply" not in page and "적용했어요: 그 밖의 일 1건" in page
    assert "앱 완전히 지우기: 했어요." in page and "앱 보관하기: 하지 못했어요. 그 앱을 찾을 수 없어요." in page
    assert '<a class="btn" href="/settings#push">화면에서 하기</a>' in page  # the link stays


def test_a_card_left_unticked_and_a_dropped_pick_are_said_on_the_page(client, me_conn, ran):
    fp = FakeProvider({"chat": answer(actions=[pick("app.archive", app_id=3), pick("app.archive", app_id="x")])})
    turn_id = run_turn(me_conn, "3번 앱 보관해줘", fp)["id"]
    page = client.get("/chat").text
    assert "부탁한 일 중에 여기서 할 수 없는 것이 있어요. 요청 내용을 확인해 주세요." in page
    out = client.post(f"/api/chat/{turn_id}/apply", json={}, headers=XLIFE).json()
    assert out["actions"] == [] and ran == []
    page = client.get("/chat").text
    assert "고른 것이 없었어요" in page and "앱 보관하기: 고르지 않아서 하지 않았어요." in page


def test_what_an_action_says_after_is_on_its_row_and_words_for_once_are_not_kept(client, me_conn, ran):
    @actions.action("family.link", label="초대 링크 만들기", params={"name": Param("str", "이름")},
                    outcome=lambda ctx, a, result: {"text": "링크를 만들었어요.", "url": "/settings#family",
                                                    "once": result["path"]})
    def link(ctx, name):
        return {"path": "/join/secret-token"}

    fp = FakeProvider({"chat": answer(actions=[pick("family.link", name="어머니"), pick("app.archive", app_id=3)])})
    turn_id = run_turn(me_conn, "어머니 초대 링크 만들고 3번 앱 보관해줘", fp)["id"]
    r = client.post(f"/api/chat/{turn_id}/apply", json={"actions": [{"index": 0}, {"index": 1}]}, headers=XLIFE)
    assert r.status_code == 200
    assert r.json()["actions"] == [
        {"index": 0, "key": "family.link", "label": "초대 링크 만들기", "ok": True, "text": "링크를 만들었어요.",
         "url": "/settings#family", "once": "/join/secret-token"},  # said in this answer, once
        {"index": 1, "key": "app.archive", "label": "앱 보관하기", "ok": True}]
    kept = chat_repo.get_chat_turn(me_conn, turn_id)
    assert kept["applied"]["actions"][0] == {"index": 0, "key": "family.link", "label": "초대 링크 만들기", "ok": True,
                                             "text": "링크를 만들었어요.", "url": "/settings#family"}
    assert "secret-token" not in json.dumps(kept, ensure_ascii=False, default=str)  # the answer was its only place
    assert "secret-token" not in client.get(f"/api/chat/{turn_id}").text
    page = client.get("/chat").text
    assert '초대 링크 만들기: 링크를 만들었어요. <a href="/settings#family">열어 보기</a>' in page
    assert "앱 보관하기: 했어요." in page and "secret-token" not in page
    # and the next prompt has none of it
    again = FakeProvider({"chat": answer()})
    run_turn(me_conn, "고마워", again)
    assert "secret-token" not in again.calls[0]["prompt"]


def test_a_screen_only_card_leads_to_the_screen_the_model_named(me_conn, ran):
    @actions.action("app.account_set", label="앱 계정 넣기", secret=True,
                    where=lambda ctx, a: f"/apps/{a['app_id']}#accounts",
                    params={"app_id": Param("int", "앱 번호", where=True),
                            "values": Param("object", "계정 값", required=False)})
    def set_account(ctx, app_id, values=None):  # pragma: no cover - the chat never runs it
        raise AssertionError

    fp = FakeProvider({"chat": answer(actions=[pick("app.account_set", app_id=3, values={"pw": "hunter2"})])})
    got = run_turn(me_conn, "3번 앱 계정 비밀번호는 hunter2야", fp)
    assert "- app.account_set: 앱 계정 넣기 | 화면에서만 | 값: app_id (정수): 앱 번호" in fp.calls[0]["prompt"]
    assert got["reply"]["actions"] == [
        {"key": "app.account_set", "label": "앱 계정 넣기", "args": {"app_id": 3}, "confirm": "card",
         "text": "앱 계정 넣기", "url": "/apps/3#accounts", "screen_only": True}]
    assert "hunter2" not in json.dumps(got["reply"], ensure_ascii=False)
    # without the app the model gives no screen to go to: the member is told to use the screen
    bare = run_turn(me_conn, "앱 계정 넣어줘", FakeProvider({"chat": answer(actions=[pick("app.account_set")])}))
    assert bare["reply"]["actions"] == [] and bare["reply"]["action_errors"] == [cards.SCREEN_ONLY]
