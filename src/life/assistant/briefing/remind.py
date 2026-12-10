"""The morning push of the master briefing, and a weekly look at the projects.
See docs/IMPLEMENTATION.md section 8.18.

Pure code, no model calls, so it runs inside the server (a worker thread, like the chat's) and
does not wait for the daily run, which the owner may run by hand. Once a day from remind_hour
(until 22:00) one push says what the briefing holds: the records due today, tomorrow, in 3 or in
7 days (life.tools.appkit.project.REMIND_DAYS) in the active apps whose reminders are on, and the new
benefits of today's benefits briefing when it is ready and not pushed yet (the daily run leaves
that push to this one until remind_hour). Once a week, on weekly_weekday, one push points to the
projects in the briefing. A payload has the count line, then a few short lines: the records due
(D-day and title) and the benefits to check (life.core.push.briefing_lines); the weekly one has a
line per app (done of all, what is next). Web push encrypts it end to end.
Each family member gets their own: the apps they see, their briefing, their devices.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime

from life.core import config
from life.tools.appkit import project
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.core.db import kv
from life.tools.appkit import repo as app_repo
from life.apps.benefits.repo import member as benefit_repo

log = logging.getLogger("life.pipeline")

KV_DAY = "remind_sent_day"
KV_WEEK = "weekly_sent_day"
QUIET_FROM_HOUR = 22
POLL_SECONDS = 600


def due_soon(me_conn, today: date) -> list[dict]:
    out = []
    for app in app_repo.list_apps(me_conn, status="active"):
        if app.get("remind") is False:
            continue
        out += [{**e, "app_name": app["name"]}
                for e in project.due_for_reminder(app, app_repo.list_records(me_conn, app["id"]), today)]
    out.sort(key=lambda e: (e["days"], e["date"]))
    return out


def _send(me_conn, payload: dict) -> dict:
    from life.core.push import send_push  # the web package sends; imported late like daily.py does

    return send_push(me_conn, payload)


def morning_body(due: list[dict], fresh: int, briefing: dict | None) -> str:
    from life.core.push import PUSH_LINES, briefing_lines, clip, dday_label

    parts = ([f"할 일 {len(due)}건"] if due else []) + ([f"확인할 혜택 {fresh}건"] if fresh else [])
    lines = [clip(f"{dday_label(e['days'])} · {e['title']} ({e['app_name']})") for e in due[:3]]
    if fresh:
        lines += briefing_lines(briefing, limit=PUSH_LINES - len(lines))
    return "\n".join([" · ".join(parts)] + lines[:PUSH_LINES])


def weekly_body(me_conn, today: date) -> str:
    from life.core.push import PUSH_LINES, clip, dday_label

    lines = []
    for app in app_repo.list_apps(me_conn, status="active"):
        records = app_repo.list_records(me_conn, app["id"])
        if not records:
            continue
        bits = []
        done = project.progress(app, records)
        if done:
            bits.append(f"{done['done']}/{done['total']} 완료")
        nxt = project.next_due(app, records, today)
        if nxt:
            bits.append(f"다음 {nxt['title']} {dday_label(nxt['days'])}")
        lines.append(clip(f"{app['name']}" + (f": {', '.join(bits)}" if bits else f" 기록 {len(records)}건")))
    return "\n".join(["진행 상황을 정리했어요."] + lines[:PUSH_LINES])


def check(me_conn, now: datetime) -> dict:
    """Send what is due at `now` (local time), each at most once a day or once a week."""
    if not config.settings().remind_hour <= now.hour < QUIET_FROM_HOUR:
        return {"skipped": "quiet_hours"}
    today = now.date()
    day = today.isoformat()
    result: dict = {}
    if kv.get(me_conn, KV_DAY) != day:
        due = due_soon(me_conn, today)
        briefing = benefit_repo.get_briefing(me_conn, day=day, kind="daily")
        fresh = 0
        if briefing is not None and not briefing.get("pushed_at"):
            fresh = max(int(briefing.get("notify_count") or 0), 0)
        if due or fresh:
            sent = _send(me_conn, {"title": "오늘 브리핑", "body": morning_body(due, fresh, briefing),
                                   "url": "/briefing", "tag": "briefing"})
            result["remind"] = sent
            if fresh and (not isinstance(sent, dict) or sent.get("sent", 0) > 0 or not sent.get("failed")):
                benefit_repo.mark_briefing_pushed(me_conn, briefing["id"])
        kv.set(me_conn, KV_DAY, day)
    if today.weekday() == config.settings().weekly_weekday and kv.get(me_conn, KV_WEEK) != day:
        busy = any(app_repo.list_records(me_conn, a["id"]) for a in app_repo.list_apps(me_conn, status="active"))
        if busy:
            result["weekly"] = _send(me_conn, {"title": "이번 주 프로젝트", "body": weekly_body(me_conn, today),
                                               "url": "/briefing#apps", "tag": "weekly"})
        kv.set(me_conn, KV_WEEK, day)
    return result


def morning_sent(me_conn, now: datetime) -> bool:
    """Whether the morning push of `now`'s day has gone (or had nothing to say)."""
    return kv.get(me_conn, KV_DAY) == now.date().isoformat()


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
