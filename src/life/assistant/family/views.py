"""가족: what 설정 > 가족 shows. No HTTP here: routes.py asks with the member's connection.

docs/impl/45-assistant-family.md
"""

from __future__ import annotations

from life.core import family as family_repo
from life.core.db import util as db_util
from life.core.db.conn import connect_member
from life.core.profile import fields
from life.core.profile import repo as profile_repo


def member_profile(me_conn, member_id: int) -> dict:
    """A member's profile (their own values and the household's): from the connection at hand when
    it is theirs, else from their own file."""
    if db_util.member_of(me_conn) == member_id:
        return profile_repo.get_profile(me_conn)
    other = connect_member(member_id)
    try:
        return profile_repo.get_profile(other)
    finally:
        other.close()


def family_view(me_conn, member: dict) -> dict:
    """설정 > 가족 for `member` (the one looking): every member with how far their profile is (the
    30% rule), and for the admin the invitations still open."""
    members = []
    for m in family_repo.list_members(me_conn):
        share = fields.completeness(member_profile(me_conn, m["id"]))
        members.append({"id": m["id"], "name": m["name"], "is_admin": m["is_admin"], "is_me": m["id"] == member["id"],
                        "percent": share["percent"], "enough": share["enough"],
                        "last_login_at": m["last_login_at"], "has_password": m["has_password"]})
    me = {"id": member["id"], "name": member["name"], "is_admin": member["is_admin"]}  # the page's JSON: nothing more
    return {"members": members, "me": me, "invite_days": family_repo.INVITE_DAYS,
            "invites": [{k: i[k] for k in ("id", "name", "expires_at")} for i in family_repo.list_invites(me_conn)]
            if member["is_admin"] else []}
