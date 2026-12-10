"""The morning push of the master briefing, and a weekly look at the projects.

Pure code, no model calls, so it runs inside the server (a worker thread, like the chat's) and
does not wait for the daily run, which the owner may run by hand. Once a day from remind_hour
(until 22:00) one push says what the briefing holds, gathered from the reports of every app
(life.core.report, registry.reports): the dates an app marks for a reminder (Coming.remind: the
records due today, tomorrow, in 3 or in 7 days in the active apps whose reminders are on) and each
app's own part (Report.digest: the new benefits of today's benefits briefing while it has not been
pushed; the daily run leaves that push to this one until remind_hour). Once a week, on
weekly_weekday, one push points to the projects in the briefing, a line per app (Report.weekly).
A payload has the count line, then a few short lines. Web push encrypts it end to end.
Each family member gets their own: the apps they see, their briefing, their devices.

docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime

from life.core import config, registry
from life.core import family as family_repo
from life.core.context import Ctx
from life.core.db import conn as db_conn
from life.core.db import kv
from life.core.db import util as db_util
from life.core.push import KV_MORNING_DAY, PUSH_LINES, QUIET_FROM_HOUR, clip, dday_label
from life.core.push import morning_sent  # noqa: F401 - asked for here too (remind.morning_sent)

log = logging.getLogger("life.pipeline")

KV_DAY = KV_MORNING_DAY
KV_WEEK = "weekly_sent_day"
POLL_SECONDS = 600
DUE_LINES = 3  # the dates the morning push spells out before the apps' own lines


def due_soon(reports: list, today: date) -> list[dict]:
    """What the apps want said this morning: their Coming marked remind, the nearest first."""
    out = [{"key": c.key, "date": c.date, "days": (date.fromisoformat(c.date) - today).days, "title": c.title,
            "source": c.source or r.app.name, "url": c.url} for r in reports for c in r.coming if c.remind]
    out.sort(key=lambda e: (e["days"], e["date"]))
    return out


def _send(me_conn, payload: dict) -> dict:
    from life.core.push import send_push  # looked up when called: tests replace it

    return send_push(me_conn, payload)


def morning_body(due: list[dict], digests: list) -> str:
    """The count line (할 일 N건 · each app's own count), then the dates and the apps' lines."""
    parts = ([f"할 일 {len(due)}건"] if due else []) + [d.head for d in digests]
    lines = [clip(f"{dday_label(e['days'])} · {e['title']} ({e['source']})") for e in due[:DUE_LINES]]
    for d in digests:
        lines += d.lines[:max(PUSH_LINES - len(lines), 0)]
    return "\n".join([" · ".join(parts)] + lines[:PUSH_LINES])


def _ctx(me_conn, today: date) -> Ctx:
    return Ctx(me=me_conn, member_id=db_util.member_of(me_conn) or db_conn.OWNER_ID, today=today)


def weekly_lines(reports: list) -> list[str]:
    """A line per app that has something to say this week (Report.weekly)."""
    return [r.weekly for r in reports if r.weekly]


def _weekly_text(lines: list[str]) -> str:
    return "\n".join(["진행 상황을 정리했어요."] + [clip(line) for line in lines][:PUSH_LINES])


def weekly_body(me_conn, today: date) -> str:
    """The weekly push as this member would get it on `today`: the apps they see, never another
    member's private ones (the reports are gathered through their own connection)."""
    with _ctx(me_conn, today) as ctx:
        return _weekly_text(weekly_lines(registry.reports(ctx)))


def check(me_conn, now: datetime) -> dict:
    """Send what is due at `now` (local time), each at most once a day or once a week."""
    if not config.settings().remind_hour <= now.hour < QUIET_FROM_HOUR:
        return {"skipped": "quiet_hours"}
    today = now.date()
    day = today.isoformat()
    morning = kv.get(me_conn, KV_DAY) != day
    weekly = today.weekday() == config.settings().weekly_weekday and kv.get(me_conn, KV_WEEK) != day
    result: dict = {}
    if not (morning or weekly):
        return result
    with _ctx(me_conn, today) as ctx:
        reports = registry.reports(ctx)
        if morning:
            due = due_soon(reports, today)
            digests = [r.digest for r in reports if r.digest is not None]
            if due or digests:
                sent = _send(me_conn, {"title": "오늘 브리핑", "body": morning_body(due, digests),
                                       "url": "/briefing", "tag": "briefing"})
                result["remind"] = sent
                if not isinstance(sent, dict) or sent.get("sent", 0) > 0 or not sent.get("failed"):
                    for d in digests:
                        if d.sent is not None:
                            d.sent()
            kv.set(me_conn, KV_DAY, day)
        if weekly:
            lines = weekly_lines(reports)
            if lines:
                result["weekly"] = _send(me_conn, {"title": "이번 주 프로젝트", "body": _weekly_text(lines),
                                                   "url": "/briefing#apps", "tag": "weekly"})
            kv.set(me_conn, KV_WEEK, day)
    return result


def check_now() -> dict:
    """check() for every member: each gets the reminders of the apps they see (their own and the
    shared ones) and of their own briefing, on their own devices. {member_id: result}."""
    family = db_conn.connect_family()
    try:
        members = [m["id"] for m in family_repo.list_members(family)]
    finally:
        family.close()
    now = datetime.now(config.TZ)
    out: dict = {}
    for member_id in members:
        conn = db_conn.connect_member(member_id)
        try:
            out[member_id] = check(conn, now)
        except Exception:  # noqa: BLE001 - one member's failure must not keep the others' pushes back
            log.exception("reminder check failed for member %s", member_id)
        finally:
            conn.close()
    return out


# --- worker ------------------------------------------------------------------------------------------

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()


def _loop(poll_seconds: float) -> None:
    while not _stop.is_set():
        try:
            check_now()
        except Exception:  # noqa: BLE001 - a failed check must not stop the reminders for good
            log.exception("reminder check failed")
        _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = POLL_SECONDS) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-remind-worker", daemon=True)
        _thread.start()


def stop_worker(timeout: float = 5.0) -> None:
    global _thread
    with _lock:
        thread = _thread
        _stop.set()
    if thread is not None:
        thread.join(timeout)
    with _lock:
        _thread = None
