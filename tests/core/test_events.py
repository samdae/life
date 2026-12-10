"""life.core.events: publish, listen, and a listener's failure stays its own."""

from __future__ import annotations

from life.core import events


def test_listeners_hear_their_kind_and_stop_when_told():
    every, mine = [], []
    stop_all = events.subscribe(every.append)
    stop_mine = events.on("profile.changed", mine.append)
    try:
        sent = events.publish("profile.changed", member_id=2, keys=["age"])
        events.publish("action", member_id=1, key="app.finish")
        assert [e.kind for e in every] == ["profile.changed", "action"]
        assert mine == [sent] and sent.member_id == 2 and sent.data == {"keys": ["age"]} and sent.at
        stop_mine()
        stop_mine()                      # twice is fine
        events.publish("profile.changed", member_id=2)
        assert len(mine) == 1 and len(every) == 3
    finally:
        stop_all()
        stop_mine()
    events.publish("profile.changed")
    assert len(every) == 3


def test_a_failing_listener_does_not_break_the_publisher_or_the_others(caplog):
    heard = []

    def broken(event):
        raise RuntimeError("boom")

    stops = [events.subscribe(broken), events.subscribe(heard.append)]
    try:
        event = events.publish("something", n=1)
    finally:
        for stop in stops:
            stop()
    assert heard == [event]
    assert "a listener of something failed" in caplog.text
