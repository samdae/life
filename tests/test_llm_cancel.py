"""Stopping a model call from another thread (life/core/llm/cancel.py)."""

from __future__ import annotations

import threading

import pytest

from life.core.llm import cancel
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMCancelled


def test_calls_outside_a_watch_are_never_cancelled():
    cancel.check()
    with cancel.on_cancel(lambda: pytest.fail("no watch, no stop")):
        pass


def test_a_set_event_stops_the_call_in_flight_and_the_next_one():
    event = threading.Event()
    stopped = threading.Event()
    with cancel.watching(event):
        with cancel.on_cancel(stopped.set):
            event.set()
            assert stopped.wait(3)  # the watcher thread killed the call
        with pytest.raises(LLMCancelled):
            cancel.check()
        with pytest.raises(LLMCancelled):
            FakeProvider({"chat": {"x": 1}}).run("chat", "p", schema={"type": "object"})
    assert cancel.current() is None
    cancel.check()  # outside the watch again


def test_a_block_that_ends_first_is_not_stopped_later():
    event = threading.Event()
    calls = []
    with cancel.watching(event):
        with cancel.on_cancel(lambda: calls.append(1)):
            pass
        event.set()
    threading.Event().wait(cancel.POLL_SECONDS * 2)
    assert calls == []
