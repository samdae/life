"""Live refresh (life.core.web.live): a watch sees a change to the member's files whoever made it,
and a page's stream says so. docs/impl/12-core-web.md"""

from __future__ import annotations

import asyncio

import pytest

from life.core import family as family_repo
from life.core.db import kv
from life.core.db.conn import connect_family, connect_member
from life.core.web import live

from tests.support.web import XLIFE


@pytest.fixture(autouse=True)
def _no_watch_left():
    yield
    live.stop()  # the files are in a folder that goes away with the test


def test_a_watch_sees_a_change_made_through_another_connection(life_home, me_conn):
    watch = live.Watch(1)
    try:
        assert watch.look() is False  # the first look only takes note
        assert watch.look() is False and watch.version == 0
        kv.set(me_conn, "any", "1")
        assert watch.look() is True and watch.version == 1
        assert watch.look() is False  # told once
        other = connect_member(1)  # a worker, or the nightly run in another process
        try:
            kv.set(other, "any", "2")
        finally:
            other.close()
        assert watch.look() is True and watch.version == 2
        me_conn.execute("SELECT 1").fetchall()  # reading changes nothing
        me_conn.commit()
        assert watch.look() is False
    finally:
        watch.close()


def test_a_watch_sees_what_the_family_shares(life_home, me_conn):
    watch = live.Watch(1)
    try:
        watch.look()
        family = connect_family()
        try:
            family_repo.rename_member(family, 1, "새 이름")
        finally:
            family.close()
        assert watch.look() is True
    finally:
        watch.close()


def test_a_watch_of_a_member_without_a_file_makes_none(life_home):
    from life.core import config

    watch = live.Watch(77)
    try:
        assert watch.look() is False
        assert not config.member_db_path(77).exists()
    finally:
        watch.close()


def test_one_watch_per_member_however_many_pages_are_open(life_home, me_conn):
    first = live.open_watch(1, poll_seconds=30)
    second = live.open_watch(1, poll_seconds=30)
    assert first is second and first.streams == 2
    live.close_watch(first)
    assert live._watches == {1: second}
    live.close_watch(second)
    assert live._watches == {}
    assert live.open_watch(1, poll_seconds=30) is not first  # a new one after the last page left


def test_the_stream_says_hello_then_tells_each_change(life_home, me_conn):
    async def read() -> list[str]:
        lines: list[str] = []
        left = {"n": 200}

        async def gone() -> bool:
            left["n"] -= 1
            return left["n"] <= 0 or len(lines) >= 4

        async for line in live.stream(1, gone, tick_seconds=0.01, ping_seconds=30, poll_seconds=0.02):
            lines.append(line)
            if len(lines) == 2:  # hello is out: now something changes
                kv.set(me_conn, "any", "1")
        return lines

    lines = asyncio.run(read())
    assert lines[0] == f"retry: {live.RETRY_MS}\n\n" and lines[1] == "event: hello\ndata: 0\n\n"
    assert "event: change\ndata: 1\n\n" in lines
    assert live._watches == {}  # the page left: nothing is watched


def test_a_quiet_stream_sends_a_line_now_and_then(life_home, me_conn):
    async def read() -> list[str]:
        lines: list[str] = []

        async def gone() -> bool:
            return len(lines) >= 4

        async for line in live.stream(1, gone, tick_seconds=0.01, ping_seconds=0.02, poll_seconds=30):
            lines.append(line)
        return lines

    assert asyncio.run(read())[2:] == [": still here\n\n", ": still here\n\n"]


def test_the_stream_needs_a_login(anon_client):
    assert anon_client.get("/api/events").status_code == 401


def test_the_stream_is_an_event_stream_of_the_member(client, monkeypatch):
    async def short(member_id, gone, **kwargs):  # the real one ends only when the page leaves
        yield live.event("hello", str(member_id))

    monkeypatch.setattr(live, "stream", short)
    r = client.get("/api/events", headers=XLIFE)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.text == "event: hello\ndata: 1\n\n"
