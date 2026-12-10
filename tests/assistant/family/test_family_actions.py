"""가족: its five actions (life/assistant/family/actions.py). Each is done twice here: through its
address, as the buttons of 설정 do, and through life.core.actions as the chat does. The password is
the one the chat never does."""

from __future__ import annotations

import pytest

from life.assistant.family import actions as family_actions
from life.core import actions, auth
from life.core import family as family_repo
from life.core.actions import ActionError
from life.core.context import Ctx

from tests.support.web import PASSWORD, XLIFE

WIFE_PASSWORD = "her own long password"
NEW_PASSWORD = "another long password"
ADMIN_ONLY = "관리자만 할 수 있어요."
NAME_RULE = "이름은 1~20자로 적어 주세요."


@pytest.fixture
def wife(life_home, me_conn, password_set):
    """A second member, not the admin, who can log in."""
    from life.core.db.conn import connect_member

    member_id = family_repo.add_member(me_conn, "아내")
    auth.set_password(me_conn, WIFE_PASSWORD, member_id)
    connect_member(member_id).close()
    return member_id


@pytest.fixture
def her(wife):
    """The wife's own logged-in client."""
    from fastapi.testclient import TestClient

    from life.boot import create_app

    with TestClient(create_app()) as client:
        r = client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD}, follow_redirects=False)
        assert r.status_code == 303
        yield client


def admin(conn) -> Ctx:
    return Ctx(me=conn, member_id=1, is_admin=True)


def chat(ctx, key, args=None, **more):
    """As the chat runs an action the member agreed to."""
    return actions.run(ctx, key, args, source="chat", **more)


def refused(ctx, key, args=None, **more) -> tuple[int, str]:
    with pytest.raises(ActionError) as caught:
        chat(ctx, key, args, **more)
    return caught.value.status, caught.value.message


def refused_card(ctx, key, args=None) -> tuple[int, str]:
    with pytest.raises(ActionError) as caught:
        actions.describe(ctx, key, args)
    return caught.value.status, caught.value.message


def test_the_chat_is_offered_the_familys_actions_by_who_asks(me_conn, wife):
    rows = {row["key"]: row for row in actions.catalog(admin(me_conn))}
    for key in ("family.invite", "family.invite_cancel", "family.rename_me"):
        assert rows[key]["confirm"] == "card" and rows[key]["help"] and "screen_only" not in rows[key]
        assert all(p["description"] for p in rows[key]["params"].values())
    assert rows["family.member_remove"]["confirm"] == "type_name" and "screen_only" not in rows["family.member_remove"]
    assert rows["family.password"]["screen_only"] is True and rows["family.password"]["params"] == {}
    with Ctx.for_member(wife) as ctx:
        hers = {row["key"] for row in actions.catalog(ctx)}
    assert {"family.rename_me", "family.password"} <= hers
    assert not hers & {"family.invite", "family.invite_cancel", "family.member_remove"}


# --- family.invite ---------------------------------------------------------------------------------


def test_an_invitation_is_made_by_the_screen_and_by_the_chat(client, me_conn):
    r = client.post("/api/family/invites", json={"name": "엄마"}, headers=XLIFE)
    assert r.status_code == 200 and set(r.json()) == {"ok", "url", "days"} and r.json()["days"] == 3
    url = r.json()["url"]
    assert url.startswith("http://testserver/join/")
    assert family_repo.find_invite(me_conn, url.rsplit("/", 1)[1])["name"] == "엄마"

    ctx = admin(me_conn)
    assert actions.describe(ctx, "family.invite", {"name": " 장모님 "})["text"] == (
        "'장모님'님을 초대하는 링크를 만들어요. 3일 동안 한 번만 쓸 수 있어요.")
    assert len(family_repo.list_invites(me_conn)) == 1  # the card made nothing
    made = chat(ctx, "family.invite", {"name": " 장모님 "})
    assert made["ok"] is True and made["days"] == 3 and made["url"] is None and made["path"].startswith("/join/")
    invite = family_repo.find_invite(me_conn, made["path"].rsplit("/", 1)[1])
    assert invite["name"] == "장모님" and invite["created_by"] == 1
    client.cookies.clear()
    assert 'value="장모님"' in client.get(made["path"]).text  # the link opens the form to join


def test_the_link_is_under_lifes_public_address_when_it_has_one(client, me_conn, monkeypatch):
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.test/")
    made = chat(admin(me_conn), "family.invite", {"name": "엄마"})
    assert made["url"] == "https://life.example.test" + made["path"]
    r = client.post("/api/family/invites", json={"name": "아빠"}, headers=XLIFE)
    assert r.status_code == 200 and r.json()["url"].startswith("https://life.example.test/join/")


def test_only_the_admin_invites_and_the_name_is_checked(client, her, me_conn, wife):
    r = her.post("/api/family/invites", json={"name": "누구"}, headers=XLIFE)
    assert (r.status_code, r.json()) == (403, {"error": ADMIN_ONLY})
    with Ctx.for_member(wife) as ctx:
        assert refused(ctx, "family.invite", {"name": "누구"}) == (403, ADMIN_ONLY)
    for body in ({"name": ""}, {"name": "   "}, {"name": "x" * 21}, {"name": None}, {}, None):
        r = client.post("/api/family/invites", json=body, headers=XLIFE)
        assert (r.status_code, r.json()) == (400, {"error": NAME_RULE}), body
    assert refused(admin(me_conn), "family.invite", {"name": "x" * 21}) == (400, NAME_RULE)
    assert refused(admin(me_conn), "family.invite", {"name": "   "}) == (400, NAME_RULE)
    assert refused_card(admin(me_conn), "family.invite", {"name": "x" * 21}) == (400, NAME_RULE)
    assert refused(admin(me_conn), "family.invite", {})[0] == 400
    assert family_repo.list_invites(me_conn) == []


# --- family.invite_cancel --------------------------------------------------------------------------


def test_an_invitation_is_taken_back_by_the_screen_and_by_the_chat(client, her, me_conn, wife):
    first = family_repo.create_invite(me_conn, "엄마", created_by=1)
    second = family_repo.create_invite(me_conn, "아빠", created_by=1)
    ids = {i["name"]: i["id"] for i in family_repo.list_invites(me_conn)}

    r = her.post(f"/api/family/invites/{ids['엄마']}/cancel", headers=XLIFE)
    assert (r.status_code, r.json()) == (403, {"error": ADMIN_ONLY})
    with Ctx.for_member(wife) as ctx:
        assert refused(ctx, "family.invite_cancel", {"name": "엄마"}) == (403, ADMIN_ONLY)
    assert family_repo.find_invite(me_conn, first)

    assert client.post(f"/api/family/invites/{ids['엄마']}/cancel", headers=XLIFE).json() == {"ok": True}
    assert family_repo.find_invite(me_conn, first) is None
    # pressed again, or for one that never was: the address has always answered ok
    assert client.post(f"/api/family/invites/{ids['엄마']}/cancel", headers=XLIFE).json() == {"ok": True}
    assert client.post("/api/family/invites/999/cancel", headers=XLIFE).json() == {"ok": True}

    ctx = admin(me_conn)
    assert actions.describe(ctx, "family.invite_cancel", {"name": "아빠"})["text"] == (
        "'아빠' 초대를 취소해요. 보낸 링크는 더 쓸 수 없어요.")
    assert family_repo.find_invite(me_conn, second)  # the card did nothing
    assert chat(ctx, "family.invite_cancel", {"name": "아빠"}) == {"ok": True}
    assert family_repo.find_invite(me_conn, second) is None and family_repo.list_invites(me_conn) == []
    # in the chat an invitation that is not there is said so
    assert refused(ctx, "family.invite_cancel", {"name": "아빠"}) == (404, "그 초대를 찾을 수 없어요.")
    assert refused_card(ctx, "family.invite_cancel", {"invite_id": ids["엄마"]}) == (404, "그 초대를 찾을 수 없어요.")
    assert refused(ctx, "family.invite_cancel", {}) == (400, "요청 내용을 확인해 주세요.")


def test_every_open_invitation_for_a_name_goes_at_once(me_conn):
    family_repo.create_invite(me_conn, "이모", created_by=1)
    family_repo.create_invite(me_conn, "이모", created_by=1)
    family_repo.create_invite(me_conn, "삼촌", created_by=1)
    ctx = admin(me_conn)
    assert "'이모' 초대 2개를 취소해요." in actions.describe(ctx, "family.invite_cancel", {"name": "이모"})["text"]
    assert chat(ctx, "family.invite_cancel", {"name": " 이모 "}) == {"ok": True}
    assert [i["name"] for i in family_repo.list_invites(me_conn)] == ["삼촌"]


# --- family.member_remove --------------------------------------------------------------------------


def test_a_member_is_removed_by_the_screens_dialog_and_by_typing_the_name_in_the_chat(client, me_conn, wife):
    other = family_repo.add_member(me_conn, "처제")
    # the screen asked "뺄까요?" in a dialog: its address takes no body, and answers as it always did
    assert client.post(f"/api/family/members/{wife}/remove", headers=XLIFE).json() == {"ok": True}
    assert family_repo.get_member(me_conn, wife)["status"] == "removed"

    ctx = admin(me_conn)
    about = actions.describe(ctx, "family.member_remove", {"name": "처제"})
    assert about["confirm"] == "type_name" and about["type"] == "처제"
    assert about["text"] == "'처제'님을 가족에서 빼요. 로그인과 알림이 끊기고, 그 사람의 기록은 남아요."
    for typed in (None, "", "처재", "아내"):
        assert refused(ctx, "family.member_remove", {"name": "처제"}, typed=typed) == (400, "이름을 그대로 적어 주세요.")
    assert family_repo.get_member(me_conn, other)["status"] == "active"
    assert chat(ctx, "family.member_remove", {"name": "처제"}, typed=" 처제 ") == {"ok": True}
    assert family_repo.get_member(me_conn, other)["status"] == "removed"
    assert [m["id"] for m in family_repo.list_members(me_conn)] == [1]


def test_a_removed_member_is_out_at_once(client, her, me_conn, wife):
    assert her.get("/settings", follow_redirects=False).status_code == 200
    assert chat(admin(me_conn), "family.member_remove", {"member_id": wife}, typed="아내") == {"ok": True}
    assert her.get("/settings", follow_redirects=False).status_code == 303  # her session ended
    assert "아내" not in client.get("/settings").text


def test_who_cannot_be_removed_and_who_cannot_remove(client, her, me_conn, wife):
    r = her.post("/api/family/members/1/remove", headers=XLIFE)
    assert (r.status_code, r.json()) == (403, {"error": ADMIN_ONLY})
    with Ctx.for_member(wife) as ctx:
        assert refused(ctx, "family.member_remove", {"member_id": 1}, typed="나") == (403, ADMIN_ONLY)

    my_name = family_repo.get_member(me_conn, 1)["name"]
    r = client.post("/api/family/members/1/remove", headers=XLIFE)
    assert (r.status_code, r.json()) == (400, {"error": "자기 자신은 뺄 수 없어요."})
    r = client.post("/api/family/members/999/remove", headers=XLIFE)
    assert (r.status_code, r.json()) == (404, {"error": "그 구성원을 찾을 수 없어요."})

    ctx = admin(me_conn)
    assert refused(ctx, "family.member_remove", {"member_id": 1}, typed=my_name) == (400, "자기 자신은 뺄 수 없어요.")
    assert refused_card(ctx, "family.member_remove", {"member_id": 1}) == (400, "자기 자신은 뺄 수 없어요.")
    assert refused(ctx, "family.member_remove", {"name": "없는 사람"}, typed="없는 사람") == (404, "그 구성원을 찾을 수 없어요.")
    assert refused(ctx, "family.member_remove", {}, typed="아내") == (400, "요청 내용을 확인해 주세요.")
    twin = family_repo.add_member(me_conn, "아내")  # two of one name: the chat cannot tell which
    assert refused(ctx, "family.member_remove", {"name": "아내"}, typed="아내") == (
        400, "같은 이름이 여럿이에요. 설정 화면에서 골라 주세요.")
    assert client.post(f"/api/family/members/{twin}/remove", headers=XLIFE).json() == {"ok": True}  # the screen can
    assert family_repo.get_member(me_conn, wife)["status"] == "active"

    assert client.post(f"/api/family/members/{wife}/remove", headers=XLIFE).json() == {"ok": True}
    r = client.post(f"/api/family/members/{wife}/remove", headers=XLIFE)  # already out
    assert (r.status_code, r.json()) == (404, {"error": "그 구성원을 찾을 수 없어요."})
    assert refused(ctx, "family.member_remove", {"member_id": wife}, typed="아내")[0] == 404


# --- family.rename_me ------------------------------------------------------------------------------


def test_my_name_is_changed_by_the_screen_and_by_the_chat(client, me_conn, wife):
    r = client.post("/api/family/me/name", json={"name": "  하늘  "}, headers=XLIFE)
    assert (r.status_code, r.json()) == (200, {"ok": True, "name": "하늘"})

    ctx = admin(me_conn)
    assert actions.describe(ctx, "family.rename_me", {"name": " 민수 "})["text"] == "내 이름을 '민수'(으)로 바꿔요."
    assert family_repo.get_member(me_conn, 1)["name"] == "하늘"  # the card changed nothing
    assert chat(ctx, "family.rename_me", {"name": " 민수 "}) == {"ok": True, "name": "민수"}
    assert 'value="민수"' in client.get("/settings").text
    with Ctx.for_member(wife) as hers:  # anyone, and only their own name
        assert chat(hers, "family.rename_me", {"name": "지은"}) == {"ok": True, "name": "지은"}
    assert [m["name"] for m in family_repo.list_members(me_conn)] == ["민수", "지은"]

    for body in ({"name": ""}, {"name": "x" * 21}, {"name": None}, {}, None):
        r = client.post("/api/family/me/name", json=body, headers=XLIFE)
        assert (r.status_code, r.json()) == (400, {"error": NAME_RULE}), body
    assert refused(ctx, "family.rename_me", {"name": "x" * 21}) == (400, NAME_RULE)
    assert refused_card(ctx, "family.rename_me", {"name": "x" * 21}) == (400, NAME_RULE)
    assert refused(ctx, "family.rename_me", {})[0] == 400
    assert family_repo.get_member(me_conn, 1)["name"] == "민수"


# --- family.password -------------------------------------------------------------------------------


def test_the_password_never_goes_through_the_chat_and_the_screen_still_changes_it(client, me_conn):
    ctx = admin(me_conn)
    passwords = {"current": PASSWORD, "password": NEW_PASSWORD}
    assert refused(ctx, "family.password", {"passwords": passwords}) == (403, "이 일은 화면에서 직접 해 주세요.")
    assert refused(ctx, "family.password") == (403, "이 일은 화면에서 직접 해 주세요.")
    assert auth.check_password(me_conn, PASSWORD) and not auth.check_password(me_conn, NEW_PASSWORD)

    # what the chat gets instead: where to go. Nothing to fill in is told to the model.
    about = actions.describe(ctx, "family.password")
    assert about["screen_only"] is True and about["url"] == "/settings" and about["args"] == {}
    assert about["text"] == "비밀번호는 설정 화면의 '계정'에서 직접 바꿔요. 채팅에는 비밀번호를 적지 마세요."
    row = next(r for r in actions.catalog(ctx) if r["key"] == "family.password")
    assert row["screen_only"] is True and row["params"] == {} and "채팅에서는 하지 않는다" in row["help"]

    ok = client.post("/api/family/me/password", json=passwords, headers=XLIFE)
    assert (ok.status_code, ok.json()) == (200, {"ok": True}) and "life_session=" in ok.headers["set-cookie"]
    assert auth.check_password(me_conn, NEW_PASSWORD) and not auth.check_password(me_conn, PASSWORD)
    assert client.get("/settings", follow_redirects=False).status_code == 200  # this device stays in


def test_the_screens_checks_of_a_new_password_say_what_they_said(client, me_conn):
    for body in ({}, None, {"current": PASSWORD}, {"password": NEW_PASSWORD}, {"current": 1, "password": NEW_PASSWORD},
                 {"current": PASSWORD, "password": ["x"]}):
        r = client.post("/api/family/me/password", json=body, headers=XLIFE)
        assert (r.status_code, r.json()) == (400, {"error": "요청 내용을 확인해 주세요."}), body
    r = client.post("/api/family/me/password", json={"current": "wrong one", "password": NEW_PASSWORD}, headers=XLIFE)
    assert (r.status_code, r.json()) == (400, {"error": "지금 비밀번호가 맞지 않아요."})
    r = client.post("/api/family/me/password", json={"current": PASSWORD, "password": "abc"}, headers=XLIFE)
    assert (r.status_code, r.json()) == (400, {"error": "비밀번호는 4자 이상이어야 해요."})
    assert "set-cookie" not in r.headers and auth.check_password(me_conn, PASSWORD)


def test_a_password_arrives_as_it_was_typed(client, me_conn):
    spaced = "  spaces at both ends  "
    r = client.post("/api/family/me/password", json={"current": PASSWORD, "password": spaced}, headers=XLIFE)
    assert r.status_code == 200
    assert auth.check_password(me_conn, spaced) and not auth.check_password(me_conn, spaced.strip())
    r = client.post("/api/family/me/password", json={"current": spaced.strip(), "password": PASSWORD}, headers=XLIFE)
    assert r.status_code == 400  # the present one is compared as typed too
    r = client.post("/api/family/me/password", json={"current": spaced, "password": PASSWORD}, headers=XLIFE)
    assert r.status_code == 200 and auth.check_password(me_conn, PASSWORD)


def test_five_wrong_guesses_shut_the_door(client, me_conn):
    wrong = {"current": "not this one", "password": NEW_PASSWORD}
    right = {"current": PASSWORD, "password": NEW_PASSWORD}
    for _ in range(5):
        assert client.post("/api/family/me/password", json=wrong, headers=XLIFE).status_code == 400
    r = client.post("/api/family/me/password", json=right, headers=XLIFE)
    assert (r.status_code, r.json()) == (429, {"error": "여러 번 틀렸어요. 15분 뒤에 다시 시도하세요."})
    assert auth.is_locked_out("testclient") and auth.is_locked_out("member:1")  # the address, as at the login, and the member
    # the same thing asked without the screen's address (Life.act) is shut too
    with pytest.raises(ActionError) as caught:
        actions.run(admin(me_conn), "family.password", {"passwords": right})
    assert caught.value.status == 429
    assert auth.check_password(me_conn, PASSWORD)


def test_a_caller_cannot_say_which_address_it_comes_from(me_conn, password_set):
    ctx = admin(me_conn)
    wrong = {"current": "not this one", "password": NEW_PASSWORD}
    with pytest.raises(ActionError) as caught:  # an address is not something the action takes
        actions.run(ctx, "family.password", {"passwords": wrong, "address": "203.0.113.9"})
    assert (caught.value.status, caught.value.message) == (400, "요청 내용을 확인해 주세요.")
    for _ in range(5):
        with pytest.raises(ActionError) as caught:
            actions.run(ctx, "family.password", {"passwords": wrong})
        assert (caught.value.status, caught.value.message) == (400, "지금 비밀번호가 맞지 않아요.")
    with pytest.raises(ActionError) as caught:
        actions.run(ctx, "family.password", {"passwords": {"current": PASSWORD, "password": NEW_PASSWORD}})
    assert caught.value.status == 429
    assert auth.is_locked_out("member:1") and not auth.is_locked_out("203.0.113.9")

    auth.reset_rate_limit()
    assert actions.run(ctx, "family.password", {"passwords": {"current": PASSWORD, "password": NEW_PASSWORD}}) == {
        "ok": True}
    assert auth.check_password(me_conn, NEW_PASSWORD)
    with pytest.raises(ActionError) as caught:  # the function itself asks for both, as text
        family_actions.change_password(ctx, {"current": NEW_PASSWORD})
    assert (caught.value.status, caught.value.message) == (400, "요청 내용을 확인해 주세요.")
