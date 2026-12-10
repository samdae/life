"""The family: choosing who logs in, invitation links, what each member sees.
See docs/DESIGN.md section 4 "가족" and IMPLEMENTATION 9.2."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from life.core import family as family_repo
from life.core.db import util as db_util
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core import auth

PASSWORD = "correct horse battery"
WIFE_PASSWORD = "her own long password"
XLIFE = {"X-Life": "1"}


@pytest.fixture
def wife(life_home, me_conn, password_set):
    member_id = family_repo.add_member(me_conn, "아내")
    auth.set_password(me_conn, WIFE_PASSWORD, member_id)
    from life.core.db.conn import connect_member

    connect_member(member_id).close()
    return member_id


def _client():
    from fastapi.testclient import TestClient

    from life.web.app import create_app

    return TestClient(create_app())


def _spec(name="가계부"):
    from life.tools.appkit.spec import validate_spec

    return validate_spec({
        "name": name, "icon": "💰", "description": "",
        "fields": [{"key": "memo", "label": "메모", "type": "text", "options": [], "required": True,
                    "unit": ""}],
        "views": [{"type": "list", "title": "기록", "field": "memo", "op": None, "period": None,
                   "group_by": None}],
        "links": [],
    })


def test_login_page_asks_who_once_there_are_two(anon_client, wife):
    html = anon_client.get("/login").text
    assert "누구예요?" in html
    assert 'value="1"' in html and f'value="{wife}"' in html
    assert "아내" in html


def test_login_page_with_one_member_has_no_choice(anon_client):
    html = anon_client.get("/login").text
    assert "누구예요?" not in html
    assert 'name="member" value="1"' in html


def test_login_needs_the_member_once_there_are_two(anon_client, wife):
    r = anon_client.post("/login", data={"password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 400
    assert "누구인지 골라 주세요" in r.text
    assert "set-cookie" not in r.headers


def test_each_member_logs_in_with_their_own_password(anon_client, wife, me_conn):
    r = anon_client.post("/login", data={"member": str(wife), "password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 401
    r = anon_client.post("/login", data={"member": "1", "password": WIFE_PASSWORD}, follow_redirects=False)
    assert r.status_code == 401
    r = anon_client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD},
                         follow_redirects=False)
    assert r.status_code == 303
    assert auth.verify_session_value(anon_client.cookies.get(auth.SESSION_COOKIE))[0] == wife
    assert family_repo.get_member(me_conn, wife)["last_login_at"]
    assert anon_client.get("/settings").status_code == 200


def test_a_removed_member_cannot_log_in(anon_client, wife, me_conn):
    family_repo.remove_member(me_conn, wife)
    html = anon_client.get("/login").text
    assert "누구예요?" not in html  # only the owner is left
    r = anon_client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD},
                         follow_redirects=False)
    assert r.status_code == 401  # the owner is taken, with the wrong password


def test_a_new_password_ends_only_that_members_sessions(life_home, wife, me_conn):
    with _client() as owner, _client() as her:
        owner.post("/login", data={"member": "1", "password": PASSWORD})
        her.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD})
        auth.set_password(me_conn, "another long password", wife)
        assert her.get("/settings", follow_redirects=False).status_code == 303
        assert owner.get("/settings", follow_redirects=False).status_code == 200


def test_an_old_owner_cookie_still_works_after_the_family_came(life_home, password_set, me_conn):
    import time

    me_conn.execute("UPDATE members SET session_epoch=0 WHERE id=1")  # as version 6 leaves it
    me_conn.commit()
    expiry = int(time.time()) + 3600
    legacy = f"{expiry}.{auth._sign(str(expiry), auth._session_key())}"
    with _client() as client:
        client.cookies.set(auth.SESSION_COOKIE, legacy)
        assert client.get("/settings", follow_redirects=False).status_code == 200


# --- invitation links ---------------------------------------------------------------------------


def test_joining_with_an_invitation(anon_client, me_conn):
    token = family_repo.create_invite(me_conn, "아내", created_by=1)
    page = anon_client.get(f"/join/{token}")
    assert page.status_code == 200
    assert 'value="아내"' in page.text
    r = anon_client.post(f"/join/{token}", data={"name": "지은", "password": WIFE_PASSWORD,
                                                 "password2": WIFE_PASSWORD}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/profile?welcome=1"
    member_id = auth.verify_session_value(anon_client.cookies.get(auth.SESSION_COOKIE))[0]
    member = family_repo.get_member(me_conn, member_id)
    assert member["name"] == "지은" and member["role"] == "member" and member["has_password"]
    from life.core import config

    assert config.member_db_path(member_id).is_file()
    assert anon_client.get("/profile").status_code == 200
    # the link is used up
    anon_client.cookies.clear()
    assert anon_client.get(f"/join/{token}").status_code == 404
    again = anon_client.post(f"/join/{token}", data={"name": "누구", "password": WIFE_PASSWORD,
                                                     "password2": WIFE_PASSWORD})
    assert again.status_code == 404
    assert len(family_repo.list_members(me_conn)) == 2


def test_join_checks_the_form(anon_client, me_conn):
    token = family_repo.create_invite(me_conn, "아내", created_by=1)
    r = anon_client.post(f"/join/{token}", data={"name": "아내", "password": WIFE_PASSWORD,
                                                 "password2": "something else"})
    assert r.status_code == 400 and "두 번 적은 비밀번호가 달라요" in r.text
    r = anon_client.post(f"/join/{token}", data={"name": "아내", "password": "abc", "password2": "abc"})
    assert r.status_code == 400 and "4자" in r.text
    r = anon_client.post(f"/join/{token}", data={"name": "  ", "password": WIFE_PASSWORD,
                                                 "password2": WIFE_PASSWORD})
    assert r.status_code == 400 and "이름" in r.text
    assert len(family_repo.list_members(me_conn)) == 1
    assert anon_client.get(f"/join/{token}").status_code == 200  # still usable


def test_expired_canceled_and_unknown_invitations(anon_client, me_conn):
    old = family_repo.create_invite(me_conn, "아내", created_by=1,
                                    now=datetime.now(timezone.utc) - timedelta(days=4))
    assert anon_client.get(f"/join/{old}").status_code == 404
    token = family_repo.create_invite(me_conn, "아내", created_by=1)
    invite_id = family_repo.list_invites(me_conn)[0]["id"]
    family_repo.cancel_invite(me_conn, invite_id)
    assert anon_client.get(f"/join/{token}").status_code == 404
    assert anon_client.get("/join/not-a-token").status_code == 404
    assert "쓸 수 없어요" in anon_client.get("/join/not-a-token").text


def test_only_one_join_per_link(me_conn):
    token = family_repo.create_invite(me_conn, "아내", created_by=1)
    invite = family_repo.find_invite(me_conn, token)
    assert family_repo.claim_invite(me_conn, invite["id"])
    assert not family_repo.claim_invite(me_conn, invite["id"])


# --- what each member sees -------------------------------------------------------------------------


def test_private_apps_and_chat_stay_with_their_member(life_home, wife, me_conn):
    from life.core.db.conn import connect_member

    private = app_repo.create_app(me_conn, _spec("내 가계부"))
    shared = app_repo.create_app(me_conn, _spec("결혼 준비"), shared=True)
    chat_repo.create_chat_turn(me_conn, "내 말")
    her = connect_member(wife)
    try:
        assert app_repo.get_app(her, private) is None
        assert app_repo.get_app(her, shared)["name"] == "결혼 준비"
        assert [a["id"] for a in app_repo.list_apps(her)] == [shared]
        assert chat_repo.list_chat_turns(her) == []
        record = app_repo.add_record(her, shared, {"memo": "청첩장"})
        assert profile_repo.get_profile(her) == {}
    finally:
        her.close()
    assert {a["id"] for a in app_repo.list_apps(me_conn)} == {private, shared}
    row = me_conn.execute("SELECT member_id FROM app_records WHERE id=?", (record,)).fetchone()
    assert row["member_id"] == wife
    with _client() as client:
        client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD})
        assert client.get(f"/apps/{private}").status_code == 404
        assert client.get(f"/apps/{shared}").status_code == 200


def _wife_client(wife):
    client = _client()
    client.__enter__()
    r = client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD}, follow_redirects=False)
    assert r.status_code == 303
    return client


def test_the_admin_sees_codex_and_claude_usage_in_the_settings(client, wife, monkeypatch):
    from life.core.llm import usage

    monkeypatch.setenv("LIFE_LLM_PROVIDER", "codex")
    monkeypatch.setenv("LIFE_CLAUDE_TASKS", "build,build_screen")
    usage.record(task="chat", tier="mid", model="gpt-6.1-terra", seconds=30, ok=True,
                 usage={"input": 12000, "output": 500})
    usage.record(task="build_screen", tier="smart", model="claude-opus-5-5", seconds=90, ok=True,
                 usage={"input": 20000, "output": 30000}, usd=0.68)
    page = client.get("/settings").text
    assert "모델 사용량" in page
    assert "Codex <span class=\"meta-text\">· 그 밖의 전부</span>" in page
    assert "Claude <span class=\"meta-text\">· 앱 만들기</span>" in page
    assert "오늘 1회 · 1.2만 토큰" in page and "오늘 1회 · 5만 토큰 · $0.68" in page
    assert "Claude API 크레딧(월 $200) · claude-opus-5-5" in page
    her = _wife_client(wife)
    try:
        assert "모델 사용량" not in her.get("/settings").text
    finally:
        her.__exit__(None, None, None)


def test_family_api_is_for_the_admin(client, wife, me_conn):
    r = client.post("/api/family/invites", json={"name": "엄마"}, headers=XLIFE)
    assert r.status_code == 200
    url = r.json()["url"]
    assert "/join/" in url and r.json()["days"] == 3
    assert family_repo.find_invite(me_conn, url.rsplit("/", 1)[1])["name"] == "엄마"
    assert client.post("/api/family/invites", json={"name": ""}, headers=XLIFE).status_code == 400
    invite_id = family_repo.list_invites(me_conn)[0]["id"]
    html = client.get("/settings").text
    assert "가족" in html and "엄마 초대" in html and "아내" in html
    her = _wife_client(wife)
    try:
        assert her.post("/api/family/invites", json={"name": "누구"}, headers=XLIFE).status_code == 403
        assert her.post(f"/api/family/invites/{invite_id}/cancel", headers=XLIFE).status_code == 403
        assert her.post("/api/family/members/1/remove", headers=XLIFE).status_code == 403
        assert her.post("/api/run", json={}, headers=XLIFE).status_code == 403
        page = her.get("/settings").text
        assert "새 가족 초대" not in page and "지금 실행" not in page
    finally:
        her.__exit__(None, None, None)
    assert client.post(f"/api/family/invites/{invite_id}/cancel", headers=XLIFE).json() == {"ok": True}
    assert family_repo.list_invites(me_conn) == []
    assert client.post("/api/family/members/1/remove", headers=XLIFE).status_code == 400
    assert client.post(f"/api/family/members/{wife}/remove", headers=XLIFE).json() == {"ok": True}
    assert family_repo.get_member(me_conn, wife)["status"] == "removed"
    assert client.post(f"/api/family/members/{wife}/remove", headers=XLIFE).status_code == 404


def test_rename_and_password_change_from_settings(client, me_conn):
    r = client.post("/api/family/me/name", json={"name": "  하늘  "}, headers=XLIFE)
    assert r.json() == {"ok": True, "name": "하늘"}
    assert client.post("/api/family/me/name", json={"name": "x" * 21}, headers=XLIFE).status_code == 400
    bad = client.post("/api/family/me/password", json={"current": "wrong one", "password": "new long password"},
                      headers=XLIFE)
    assert bad.status_code == 400 and "지금 비밀번호" in bad.json()["error"]
    short = client.post("/api/family/me/password", json={"current": PASSWORD, "password": "abc"}, headers=XLIFE)
    assert short.status_code == 400
    ok = client.post("/api/family/me/password", json={"current": PASSWORD, "password": "new long password"},
                     headers=XLIFE)
    assert ok.status_code == 200 and "life_session=" in ok.headers["set-cookie"]
    assert client.get("/settings", follow_redirects=False).status_code == 200  # this device stays in
    assert auth.check_password(me_conn, "new long password")


def test_only_the_maker_shares_or_deletes_an_app(client, wife, me_conn):
    app_id = app_repo.create_app(me_conn, _spec("결혼 준비"), shared=True)
    her = _wife_client(wife)
    try:
        r = her.post(f"/api/apps/{app_id}/share", json={"shared": False}, headers=XLIFE)
        assert r.status_code == 403
        html = her.get(f"/apps/{app_id}").text
        assert "가족과 같이 쓰는 앱" in html and "나만 쓰기로 바꾸기" not in html
        app_repo.set_app_status(me_conn, app_id, "archived")
        r = her.post(f"/api/apps/{app_id}/delete", json={"name": "결혼 준비"}, headers=XLIFE)
        assert r.status_code == 403
        app_repo.set_app_status(me_conn, app_id, "active")
    finally:
        her.__exit__(None, None, None)
    assert "나만 쓰기로 바꾸기" in client.get(f"/apps/{app_id}").text
    r = client.post(f"/api/apps/{app_id}/share", json={"shared": False}, headers=XLIFE)
    assert r.json() == {"ok": True, "shared": False}
    assert client.post(f"/api/apps/{app_id}/share", json={"shared": "yes"}, headers=XLIFE).status_code == 400


def test_chat_and_questions_go_to_the_member_who_wrote(life_home, wife, me_conn, monkeypatch):
    from life.core.db.conn import connect_member
    from life.core.llm.fake import FakeProvider
    from life.assistant.chat import ask, chat

    turn_id = chat.submit_message("나는 92년생이야", wife)
    fp = FakeProvider({"chat": {"reply": "알겠어요.", "values": [], "answers": [], "ask": "", "open": None,
                                "records": [], "build": None, "finish": None, "lookup": None}})
    assert chat.process_next(fp) is True
    her = connect_member(wife)
    try:
        assert chat_repo.get_chat_turn(her, turn_id)["status"] == "done"
        ask_id = ask.submit_question("월세 공제가 뭐야?", None, wife)
        assert chat_repo.get_ask(her, ask_id)["status"] == "queued"
    finally:
        her.close()
    assert chat_repo.get_chat_turn(me_conn, turn_id) is None  # not the owner's
    assert chat_repo.get_ask(me_conn, ask_id) is None or chat_repo.get_ask(me_conn, ask_id)["question"] != "월세 공제가 뭐야?"
    seen = []
    monkeypatch.setattr(ask, "_answer", lambda policy, me, a, provider: seen.append(db_util.member_of(me)) or
                        {"answer": "답", "citations": [], "uncertain": False, "missing": [], "followups": []})
    assert ask.process_next(fp) is True
    assert seen == [wife]
    assert ask.process_next(fp) is False


def test_the_model_never_reads_another_members_private_app(life_home, wife, me_conn):
    """What the chat model and the weekly push get for the wife: the shared app and its records,
    never the owner's private apps (active or archived) or their records."""
    from datetime import date

    from life.core.db.conn import connect_member
    from life.core.llm.fake import FakeProvider
    from life.assistant.chat import chat
    from life.assistant.briefing import remind

    private = app_repo.create_app(me_conn, _spec("비밀 가계부"))
    app_repo.add_record(me_conn, private, {"memo": "비밀메모123"})
    old = app_repo.create_app(me_conn, _spec("지난 비밀 일기"))
    app_repo.add_record(me_conn, old, {"memo": "지난비밀456"})
    app_repo.set_app_status(me_conn, old, "archived")
    shared = app_repo.create_app(me_conn, _spec("결혼 준비"), shared=True)
    app_repo.add_record(me_conn, shared, {"memo": "청첩장"})
    reply = {"reply": "네.", "values": [], "answers": [], "ask": "", "open": None, "records": [],
             "build": None, "finish": None, "lookup": None}

    fp = FakeProvider({"chat": reply})
    chat.submit_message("우리 앱들 기록 뭐 있어?", wife)
    assert chat.process_next(fp) is True
    prompt = fp.calls[0]["prompt"]
    assert "결혼 준비" in prompt and "청첩장" in prompt
    for secret in ("비밀 가계부", "비밀메모123", "지난 비밀 일기", "지난비밀456"):
        assert secret not in prompt

    mine = FakeProvider({"chat": reply})
    chat.submit_message("우리 앱들 기록 뭐 있어?", 1)
    assert chat.process_next(mine) is True
    assert "비밀메모123" in mine.calls[0]["prompt"] and "청첩장" in mine.calls[0]["prompt"]

    her = connect_member(wife)
    try:
        weekly = remind.weekly_body(her, date(2026, 12, 7))
    finally:
        her.close()
    assert "결혼 준비" in weekly and "비밀" not in weekly


def test_reminders_go_to_each_member(life_home, wife, me_conn, monkeypatch):
    from life.assistant.briefing import remind

    calls = []
    monkeypatch.setattr(remind, "check", lambda conn, now: calls.append(db_util.member_of(conn)) or {})
    assert set(remind.check_now()) == {1, wife}
    assert sorted(calls) == [1, wife]
    family_repo.remove_member(me_conn, wife)
    calls.clear()
    remind.check_now()
    assert calls == [1]


def test_the_family_sees_who_applied(client, wife, me_conn, seeded):
    from life.core.db.conn import connect_member

    item_id = seeded["item_id"]
    her = connect_member(wife)
    try:
        benefit_repo.set_item_state(her, item_id, "done")
    finally:
        her.close()
    assert "아내 신청함" in client.get(f"/items/{item_id}").text
    her = connect_member(wife)
    try:
        benefit_repo.set_item_state(her, item_id, None)
    finally:
        her.close()
    assert "아내 신청함" not in client.get(f"/items/{item_id}").text


def test_household_values_are_shared_and_personal_ones_are_not(life_home, wife, me_conn):
    from life.core.db.conn import connect_member

    profile_repo.set_profile_values(me_conn, {"region_sido": "서울특별시", "birth_year": 1990})
    her = connect_member(wife)
    try:
        profile = profile_repo.get_profile(her)
        assert profile.get("region_sido") == "서울특별시"
        assert "birth_year" not in profile
        profile_repo.set_profile_values(her, {"birth_year": 1992, "household_size": 2})
    finally:
        her.close()
    mine = profile_repo.get_profile(me_conn)
    assert mine["birth_year"] == 1990 and mine["household_size"] == 2
