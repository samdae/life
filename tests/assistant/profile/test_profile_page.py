"""프로필 (life/assistant/profile): the page, saving, the 내 정보 card of 설정, and its script as a page of the shell."""

from __future__ import annotations

import re

from life.core.profile import fields
from life.core.profile import repo as profile_repo

from tests.support.web import XLIFE


def test_the_page_is_the_form_of_every_group_with_the_share_card(client, me_conn):
    page = client.get("/profile").text
    assert 'data-page="profile"' in page and 'id="profile-form"' in page
    assert page.count('<details class="group"') == len([g for g, _ in fields.GROUPS
                                                         if any(f.group == g for f in fields.INPUT_FIELDS)])
    assert "아직 입력한 정보가 없어요" in page and "data-share" in page and "내 정보 0%" in page
    # a React page (ui/profile.page.tsx; one input is core/profile/ui/fields.tsx)
    assert "/static/profile.js" not in page and "/static/fields.js" not in page
    assert "<script>" not in page  # nothing inline


def test_a_new_member_is_greeted_by_name(client, me_conn):
    from life.core import family as family_repo

    family_repo.rename_member(me_conn, 1, "민수")
    page = client.get("/profile?welcome=1").text
    assert "<strong>민수님, 반가워요.</strong>" in page and "30% 넘게 채우면" in page
    assert "반가워요" not in client.get("/profile").text


def test_saving_sends_back_how_far_the_profile_is(client, me_conn, request):
    r = client.put("/api/profile", json={"values": {"birth_year": 1990}}, headers=XLIFE)
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and body["saved"] == {"birth_year": 1990}
    assert set(body["share"]) == {"percent", "enough", "text"} and body["share"]["enough"] is False
    assert body["share"]["text"].startswith("30%부터 혜택을 찾아요.")
    assert profile_repo.get_profile(me_conn)["birth_year"] == 1990

    request.getfixturevalue("enough_profile")  # from here the profile is past 30%
    r = client.put("/api/profile", json={"values": {"birth_year": 1991}}, headers=XLIFE)
    assert r.json()["share"]["enough"] is True
    assert r.json()["share"]["text"] == "혜택을 찾고 있어요. 더 채울수록 판정이 정확해져요."
    page = client.get("/profile").text
    assert f'내 정보 {r.json()["share"]["percent"]}%' in page and "아직 입력한 정보가 없어요" not in page


def test_a_wrong_value_saves_nothing_and_names_the_field(client, me_conn):
    r = client.put("/api/profile", json={"values": {"birth_year": "abc", "no_such_field": 1}}, headers=XLIFE)
    body = r.json()
    assert r.status_code == 400 and body["ok"] is False and body["error"] == "입력한 값을 확인해 주세요."
    assert set(body["errors"]) == {"birth_year", "no_such_field"} and body["errors"]["no_such_field"] == "알 수 없는 항목이에요."
    assert profile_repo.get_profile(me_conn) == {}
    for bad in ({}, {"values": [1]}, None):
        assert client.put("/api/profile", json=bad, headers=XLIFE).status_code == 400


def test_the_settings_card_says_how_far_and_links_to_the_page(client, me_conn, request):
    page = client.get("/settings").text
    assert 'id="me"' in page and 'href="/profile"' in page and "아직 비어 있어요 · 내 정보 0% · 30%부터 혜택을 찾아요" in page
    assert page.index('id="me"') < page.index('id="family"')  # the first card of 설정
    request.getfixturevalue("enough_profile")  # from here the profile is past 30%
    page = client.get("/settings").text
    assert re.search(r"\d+개 중 \d+개 채움 · 내 정보 \d+% · 혜택을 찾고 있어요", page)


# --- 설정's cards (React: each domain's ui/*.section.tsx) ------------------------------------------------


def test_rows_that_come_and_go_carry_a_key(client, me_conn):
    from life.core import family as family_repo
    from life.core.llm import usage

    wife = family_repo.add_member(me_conn, "아내")
    family_repo.create_invite(me_conn, "엄마", created_by=1)
    invite = family_repo.list_invites(me_conn)[0]["id"]
    usage.record(task="chat", tier="mid", model="gpt-6.1-terra", seconds=30, ok=True, usage={"input": 100, "output": 5})
    page = client.get("/settings").text
    for key in ("member-1", f"member-{wife}", f"invite-{invite}", "usage-codex", "usage-claude"):
        assert page.count(f'data-key="{key}"') == 1, key
