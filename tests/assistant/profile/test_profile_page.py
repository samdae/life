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
    # fields.js (reading one input) comes before the page's own script, each once
    scripts = re.findall(r'<script src="(/static/[^"?]+)[^"]*" defer>', page)
    assert scripts.count("/static/fields.js") == 1 and scripts.count("/static/profile.js") == 1
    assert scripts.index("/static/fields.js") < scripts.index("/static/profile.js")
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


# --- the scripts of these four domains are pages of the shell (docs/impl/00-ground-rules.md 7) --------

PAGE_SCRIPTS = {"profile.js": "profile", "settings.js": "settings", "family.js": "settings", "suggest.js": "settings"}


def _script(client, name: str) -> str:
    r = client.get(f"/static/{name}")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"], name
    return re.sub(r"/\*.*?\*/", "", r.text, flags=re.S)  # without its comments


def test_each_script_registers_its_page_and_keeps_nothing_between_showings(client):
    for name, page in PAGE_SCRIPTS.items():
        code = _script(client, name)
        # mount, update (the page was drawn again in place) and unmount: with update on every part the
        # shell patches the page in place instead of drawing it anew
        assert f'Life.page("{page}", {{' in code, name
        for part in ("mount: function (root)", "update: function (root)", "unmount: function ()"):
            assert code.count(part) == 1, (name, part)
        # nothing runs at load or reaches past the page: not the document, not the window, not the address
        for banned in ("DOMContentLoaded", "document.", "window.addEventListener", "location.", "fetch(",
                       "setInterval(", "setTimeout("):
            assert banned not in code, (name, banned)


def test_each_script_listens_on_the_page_only_and_stops_when_it_leaves(client):
    """A listener on the page's root finds a card's elements when something is pressed, so a card the
    shell drew again in place needs no binding again; unmount takes every listener off."""
    for name in PAGE_SCRIPTS:
        code = _script(client, name)
        added = re.findall(r"(\w+)\.addEventListener\((\"\w+\", \w+)\)", code)
        assert added and {who for who, _ in added} == {"root"}, (name, added)
        removed = re.findall(r"(\w+)\.removeEventListener\((\"\w+\", \w+)\)", code)
        assert sorted(what for _, what in added) == sorted(what for _, what in removed), name
        assert {who for who, _ in removed} == {"page"}, name
        assert code.count(".addEventListener(") == len(added), name  # none of another shape


def test_the_page_is_asked_for_again_only_after_the_button_is_free(client):
    """Life.refresh() comes once Life.busy is over, never inside its work."""
    family = _script(client, "family.js")
    assert family.count("Life.refresh()") == 1
    assert re.search(r"\}, busyLabel\)\.then\(function \(\) \{\s*if \(ok\) Life\.refresh\(\);\s*\}\);", family)
    # the theme and AI 모델: no busy button; saved, then brought over by the shell (a refusal is not)
    settings = _script(client, "settings.js")
    assert settings.count("Life.refresh()") == 2 and "data-theme" not in settings.replace("[data-theme-panel]", "")
    assert re.search(r"modelsError\(e\.message\);\s*return;\s*\}\s*Life\.toast\(\"바꿨어요\.\"\);\s*Life\.refresh\(\);", settings)
    for name in ("suggest.js", "profile.js"):  # these leave the redraw to the shell
        assert "Life.refresh" not in _script(client, name), name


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
