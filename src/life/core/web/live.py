"""Live refresh: an open page hears that the member's data changed, and draws itself again
(app.js: the stream at GET /api/events, then Life.refresh).

What is watched is the database files themselves: PRAGMA data_version is a number that moves when
another connection commits. So a change is seen whoever made it: a request, a worker thread of the
server (the chat, the reminders), the nightly run in another process. Nothing has to remember to
say "I changed something".

One thread looks once a second at the files of the members who have a page open (their own file,
the family's, the policy database). A stream only waits for its member's number to move; it never
touches a database, so it costs the event loop nothing.

docs/impl/12-core-web.md"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable

from life.core import config

log = logging.getLogger("life.web")

POLL_SECONDS = 1.0     # how often the files are looked at
TICK_SECONDS = 0.5     # how often a stream looks at its member's number
PING_SECONDS = 20.0    # a line now and then, so nothing in between (the tunnel) closes a quiet stream
RETRY_MS = 3000        # the browser asks again this long after the stream broke


class Watch:
    """One member's files, and a number that moves when any of them changed."""

    def __init__(self, member_id: int):
        self.member_id = member_id
        self.version = 0
        self.streams = 0
        self.paths: list[Path] = [config.member_db_path(member_id), config.me_db_path(), config.policy_db_path()]
        self._conns: dict[Path, sqlite3.Connection] = {}
        self._seen: dict[Path, int] = {}
        self._lock = threading.Lock()

    def _data_version(self, path: Path) -> int | None:
        conn = self._conns.get(path)
        if conn is None:
            if not path.exists():
                return None  # connecting would make the file
            conn = self._conns[path] = sqlite3.connect(str(path), check_same_thread=False, timeout=0.2)
        return conn.execute("PRAGMA data_version").fetchone()[0]

    def look(self) -> bool:
        """True when a file changed since the last look (the first look only takes note)."""
        moved = False
        with self._lock:
            for path in self.paths:
                try:
                    now = self._data_version(path)
                except sqlite3.Error:
                    continue  # busy this instant: the next look sees it
                if now is None:
                    continue
                if path in self._seen and self._seen[path] != now:
                    moved = True
                self._seen[path] = now
            if moved:
                self.version += 1
        return moved

    def close(self) -> None:
        with self._lock:
            for conn in self._conns.values():
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._conns.clear()
            self._seen.clear()


_lock = threading.Lock()
_watches: dict[int, Watch] = {}
_thread: threading.Thread | None = None
_stop = threading.Event()


def _run(poll_seconds: float) -> None:
    while not _stop.wait(poll_seconds):
        with _lock:
            watches = list(_watches.values())
        for watch in watches:
            try:
                watch.look()
            except Exception:  # noqa: BLE001 - one member's files must not stop the others' pages
                log.exception("live: looking at member %s failed", watch.member_id)


def _ensure_thread(poll_seconds: float) -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_run, args=(poll_seconds,), name="life-live", daemon=True)
    _thread.start()


def open_watch(member_id: int, *, poll_seconds: float = POLL_SECONDS) -> Watch:
    """The member's watch, shared by all their open pages. Pair with close_watch()."""
    with _lock:
        watch = _watches.get(member_id)
        if watch is None:
            watch = _watches[member_id] = Watch(member_id)
            watch.look()  # from now on: what changes after the page was drawn
        watch.streams += 1
        _ensure_thread(poll_seconds)
        return watch


def close_watch(watch: Watch) -> None:
    with _lock:
        watch.streams -= 1
        if watch.streams > 0:
            return
        if _watches.get(watch.member_id) is watch:
            del _watches[watch.member_id]
    watch.close()


def stop() -> None:
    """Stop looking (tests; the server just ends)."""
    global _thread
    _stop.set()
    thread, _thread = _thread, None
    if thread is not None:
        thread.join(timeout=5)
    with _lock:
        watches = list(_watches.values())
        _watches.clear()
    for watch in watches:
        watch.close()


def event(name: str, data: str = "") -> str:
    return f"event: {name}\ndata: {data}\n\n"


async def stream(member_id: int, gone: Callable[[], Awaitable[bool]], *, tick_seconds: float = TICK_SECONDS,
                 ping_seconds: float = PING_SECONDS, poll_seconds: float = POLL_SECONDS) -> AsyncIterator[str]:
    """The lines of one page's stream: "hello" at once, "change" when the member's data moved, a
    comment now and then while it is quiet. Ends when gone() says the page left."""
    watch = open_watch(member_id, poll_seconds=poll_seconds)
    try:
        seen = watch.version
        yield f"retry: {RETRY_MS}\n\n"
        yield event("hello", str(seen))
        quiet = 0.0
        while not await gone():
            await asyncio.sleep(tick_seconds)
            quiet += tick_seconds
            if watch.version != seen:
                seen = watch.version
                quiet = 0.0
                yield event("change", str(seen))
            elif quiet >= ping_seconds:
                quiet = 0.0
                yield ": still here\n\n"
    finally:
        close_watch(watch)
