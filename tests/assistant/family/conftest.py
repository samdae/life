"""Fixtures of the family's tests: a second member who is not the admin."""

from __future__ import annotations

import pytest

WIFE_PASSWORD = "her own long password"


@pytest.fixture
def wife(life_home, me_conn, password_set):
    """A second member, not the admin, who can log in. Their id."""
    from life.core import auth
    from life.core import family as family_repo
    from life.core.db.conn import connect_member

    member_id = family_repo.add_member(me_conn, "아내")
    auth.set_password(me_conn, WIFE_PASSWORD, member_id)
    connect_member(member_id).close()  # their own file
    return member_id


@pytest.fixture
def her(wife):
    """The wife's own logged-in client."""
    from life.boot import create_app
    from tests.support.web import RenderingClient

    with RenderingClient(create_app()) as client:
        r = client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD}, follow_redirects=False)
        assert r.status_code == 303
        yield client
