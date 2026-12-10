"""Events: a domain says that something happened, without knowing who listens.

    events.publish("profile.changed", member_id=1)
    stop = events.on("profile.changed", fn)      # fn(event); stop() ends it
    stop = events.subscribe(fn)                  # every event

In this process only (the server and its workers). What the pages show does not rest on it: the live
refresh watches the databases themselves (life.core.web.live), so a change made by the daily job in
another process shows too. Use an event when another domain must *do* something about a change.

Known kinds (add a line here when a domain starts publishing one):
- "action"            an action ran (life.core.actions.run): key
- "profile.changed"   a member's profile values changed: keys
- "app.job_stopped"   an app's job failed three times in a row and stopped (the app kit's jobs.run_job):
                      app_id, job, error; member_id is the owner it ran for. The builder tries to fix it
                      (life.assistant.builder.heal)
- "app.purged"        an app was removed for good (the app kit's app.purge): app_id, name. Its id is
                      never given to another app, so what is kept under that id can go at any time
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from life.core.config import now_iso

log = logging.getLogger("life.events")


@dataclass(frozen=True)
class Event:
    kind: str
    member_id: int | None = None          # whose data it is about; None: the whole family
    data: dict = field(default_factory=dict)
    at: str = ""


_lock = threading.Lock()
_listeners: list[tuple[str | None, Callable[[Event], Any]]] = []


def subscribe(fn: Callable[[Event], Any], kind: str | None = None) -> Callable[[], None]:
    """Call fn for every event (or only those of one kind). Returns the function that stops it."""
    entry = (kind, fn)
    with _lock:
        _listeners.append(entry)

    def stop() -> None:
        with _lock:
            if entry in _listeners:
                _listeners.remove(entry)

    return stop


def on(kind: str, fn: Callable[[Event], Any]) -> Callable[[], None]:
    return subscribe(fn, kind)


def publish(kind: str, *, member_id: int | None = None, **data: Any) -> Event:
    """Tell the listeners. A listener that fails is logged and the rest still hear it: the one who
    publishes must not break because of who listens."""
    event = Event(kind=kind, member_id=member_id, data=data, at=now_iso())
    with _lock:
        listeners = list(_listeners)
    for wanted, fn in listeners:
        if wanted is not None and wanted != kind:
            continue
        try:
            fn(event)
        except Exception:  # noqa: BLE001
            log.exception("a listener of %s failed", kind)
    return event
