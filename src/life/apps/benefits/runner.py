"""The daily run started by hand: one background thread of the server process (the `benefit.run` action).
The scheduled runs are the `run-daily` command (pipeline/cli.py); both end in pipeline/daily.py.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Sequence

from life.apps.benefits.pipeline import daily
from life.apps.benefits.repo import runs as runs_repo

log = logging.getLogger("life.web")

_lock = threading.Lock()
_thread: threading.Thread | None = None

# What the thread calls instead of run_daily when set. routes.py puts its `_run_daily` here, the name the
# shell's API tests replace.
work: Callable[[Sequence[str] | None], object] | None = None


def run_daily(steps: Sequence[str] | None):
    """The run itself: every step, or only the given ones."""
    if steps is None:
        return daily.run_daily()
    return daily.run_daily(steps=list(steps))


def thread() -> threading.Thread | None:
    """The thread of the last run started here (alive or finished), None before the first."""
    return _thread


def start(me, steps: Sequence[str] | None) -> bool:
    """Start the daily run in the background. False, and nothing started, while a run is going: the one
    started here before, or any daily run still marked running in the family's database."""
    global _thread
    with _lock:
        if (_thread is not None and _thread.is_alive()) or runs_repo.has_running_run(me, "daily"):
            return False

        def target():
            try:
                (work or run_daily)(steps)
            except Exception:  # noqa: BLE001
                log.exception("manual run failed")

        _thread = threading.Thread(target=target, name="life-run", daemon=True)
        _thread.start()
    return True
