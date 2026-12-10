"""가족: what 설정 > 가족 shows (life/assistant/family/views.py)."""

from __future__ import annotations

from life.assistant.family import views
from life.core import family as family_repo
from life.core.context import Ctx
from life.core.db.conn import connect_member
from life.core.profile import repo as profile_repo


def test_the_card_lists_every_member_with_how_far_their_profile_is(me_conn, wife, enough_profile):
    me = family_repo.get_member(me_conn, 1)
    view = views.family_view(me_conn, me)
    assert [(m["id"], m["name"], m["is_me"], m["is_admin"]) for m in view["members"]] == [
        (1, me["name"], True, True), (wife, "아내", False, False)]
    mine, hers = view["members"]
    assert mine["enough"] is True and mine["percent"] >= 30
    assert hers["enough"] is False and hers["percent"] == 0 and hers["has_password"] is True
    # the page carries only what the cards draw of the one looking (never the session or a password)
    assert view["me"] == {"id": 1, "name": me["name"], "is_admin": True}
    assert view["invite_days"] == 3 and view["invites"] == []

    family_repo.create_invite(me_conn, "엄마", created_by=1)
    invites = views.family_view(me_conn, me)["invites"]
    assert [i["name"] for i in invites] == ["엄마"] and set(invites[0]) == {"id", "name", "expires_at"}  # the admin sees them

    with Ctx.for_member(wife) as ctx:  # the same card for her: no invitations, the same numbers
        seen_by_her = views.family_view(ctx.me, family_repo.get_member(ctx.me, wife))
    assert seen_by_her["invites"] == [] and [m["is_me"] for m in seen_by_her["members"]] == [False, True]
    assert [m["percent"] for m in seen_by_her["members"]] == [mine["percent"], 0]


def test_a_members_profile_is_their_own_values_and_the_households(me_conn, wife):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990, "region_sido": "서울특별시"})
    her_conn = connect_member(wife)
    try:
        profile_repo.set_profile_values(her_conn, {"birth_year": 1992})
    finally:
        her_conn.close()
    assert views.member_profile(me_conn, 1)["birth_year"] == 1990  # the connection at hand is the owner's
    hers = views.member_profile(me_conn, wife)  # read from her own file
    assert hers["birth_year"] == 1992 and hers["region_sido"] == "서울특별시"


def test_a_removed_member_is_not_on_the_card(client, me_conn, wife):
    family_repo.remove_member(me_conn, wife)
    view = views.family_view(me_conn, family_repo.get_member(me_conn, 1))
    assert [m["id"] for m in view["members"]] == [1]
    assert "아내" not in client.get("/settings").text
