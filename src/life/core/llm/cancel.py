"""Stopping a model call from another thread: the chat's 멈추기 (docs/impl/11-core-llm.md section 1).

A worker runs its calls inside `watching(event)`. Setting the event from another thread makes
the call in flight end at once (the Codex process tree is killed, the Claude stream is closed)
and raise LLMCancelled; a call that starts after it raises at once. Calls outside `watching`
are never cancelled.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Iterator

from life.core.llm.provider import LLMCancelled

_local = threading.local()
POLL_SECONDS = 0.5


def current() -> threading.Event | None:
    return getattr(_local, "event", None)


@contextmanager
def watching(event: threading.Event) -> Iterator[threading.Event]:
    before = current()
    _local.event = event
    try:
        yield event
    finally:
        _local.event = before


def check() -> None:
    """Raise LLMCancelled when the running work was stopped."""
    event = current()
    if event is not None and event.is_set():
        raise LLMCancelled("멈췄어요.")


@contextmanager
def on_cancel(stop: Callable[[], None]) -> Iterator[None]:
    """Call `stop` (from a watcher thread) if the work is stopped while the block runs."""
    event = current()
    if event is None:
        yield
        return
    done = threading.Event()

    def watch() -> None:
        while not done.is_set():
            if event.wait(POLL_SECONDS):
                if not done.is_set():
                    try:
                        stop()
                    except Exception:  # noqa: BLE001 - best effort; the caller sees the cancel anyway
                        pass
                return

    watcher = threading.Thread(target=watch, name="life-llm-cancel", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
