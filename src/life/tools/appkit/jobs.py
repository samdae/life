"""The apps' scheduled jobs and their runs.

A worker thread looks every minute for jobs that are due: an active app with code, a job whose
`every` has passed since its last run, inside its `when` window (and on a weekday when it says
so). A job runs for the app's owner (their accounts, their pushes). At most one run per app at a
time and three in all. Three failures in a row stop the job until a run succeeds again (the owner
gets one push saying so); the app page can run it by hand.

docs/impl/22-tools-appkit.md "Server code"."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from life.core import config, events
from life.tools.appkit import code as app_code
from life.tools.appkit import containers
from life.tools.appkit import runner
from life.tools.appkit import spec as app_spec
from life.core.db import conn as db_conn
from life.tools.appkit import repo as app_repo

log = logging.getLogger("life.apps")

POLL_SECONDS = 60
MAX_PARALLEL = 3
FAILS_TO_STOP = 3
LOG_TAIL_LINES = 40
INTERRUPTED = "life 서버가 다시 켜지느라 중간에 멈췄어요. 다음 차례에 다시 해요."


def _at(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(config.TZ)
    except ValueError:
        return None


def in_window(job: dict, now: datetime) -> bool:
    if job.get("weekdays") and now.weekday() >= 5:
        return False
    when = job.get("when") or ""
    if not when:
        return True
    start, end = when.split("-")
    hm = now.strftime("%H:%M")
    return start <= hm < end if start <= end else (hm >= start or hm < end)


def stopped(runs: list[dict]) -> bool:
    """The last FAILS_TO_STOP finished runs (newest first) all failed. A run cut short by a restart
    (INTERRUPTED) is not the code's failure: it does not count."""
    done = [r for r in runs if r.get("finished_at") and r.get("error") != INTERRUPTED][:FAILS_TO_STOP]
    return len(done) == FAILS_TO_STOP and not any(r["ok"] for r in done)


def due(app: dict, job: dict, runs: list[dict], now: datetime) -> bool:
    if not in_window(job, now) or stopped(runs):
        return False
    if any(not r.get("finished_at") for r in runs[:1]):
        return False  # running
    last = _at(runs[0]["started_at"]) if runs else None
    return last is None or now - last >= timedelta(seconds=app_spec.EVERY[job["every"]])


def run_job(app: dict, job_key: str, member_id: int, *, manual: bool = False) -> dict:
    """Run one job or action now, record it in job_runs and tell the owner when the job stops."""
    family = db_conn.connect_family()
    try:
        run_id = app_repo.start_job_run(family, app["id"], job_key, member_id, manual=manual)
    finally:
        family.close()
    if run_id is None:  # the app was removed for good after the caller read it
        return runner.failed(runner.GONE)
    result = runner.run(app, job_key, member_id=member_id)
    tail = "\n".join((result.get("logs") or [])[-LOG_TAIL_LINES:])
    if result.get("traceback"):
        tail = (tail + "\n" + result["traceback"]).strip()
    family = db_conn.connect_family()
    try:
        app_repo.finish_job_run(family, run_id, ok=bool(result.get("ok")), error=result.get("error"),
                               log_tail=tail[-6000:], result=result.get("result"))
        runs = app_repo.list_job_runs(family, app["id"], job_key, limit=FAILS_TO_STOP)
    finally:
        family.close()
    if not result.get("ok") and not manual and stopped(runs):
        _tell_stopped(app, job_key, member_id, result.get("error") or "")
        events.publish("app.job_stopped", member_id=member_id, app_id=app["id"], job=job_key,
                       error=result.get("error") or "")
    return result


def _tell_stopped(app: dict, job_key: str, member_id: int, error: str) -> None:
    from life.core.push import clip, send_push

    label = next((j["label"] for j in app["spec"].get("jobs") or [] if j["key"] == job_key), job_key)
    conn = db_conn.connect_member(member_id)
    try:
        send_push(conn, {"title": f"{app['name']}: '{label}'을 멈췄어요",
                         "body": clip(f"세 번 이어서 실패했어요. {error}", 120) + "\n앱에서 고치기를 눌러 주세요.",
                         "url": f"/apps/{app['id']}", "tag": f"app-{app['id']}-stopped"})
    except Exception as exc:  # noqa: BLE001
        log.warning("jobs: stop push failed: %s", exc)
    finally:
        conn.close()


def jobs_view(app: dict) -> list[dict]:
    """The app's jobs with their last run and whether they stopped (for the app page and the bridge)."""
    family = db_conn.connect_family()
    try:
        out = []
        for job in app["spec"].get("jobs") or []:
            runs = app_repo.list_job_runs(family, app["id"], job["key"], limit=FAILS_TO_STOP)
            last = runs[0] if runs else None
            out.append({"key": job["key"], "label": job["label"], "every": job["every"],
                        "every_label": app_spec.EVERY_LABELS[job["every"]], "when": job["when"],
                        "stopped": stopped(runs),
                        "last": None if last is None else {
                            "started_at": last["started_at"], "finished_at": last["finished_at"],
                            "ok": None if last["ok"] is None else bool(last["ok"]), "error": last["error"]}})
        return out
    finally:
        family.close()


def due_jobs(now: datetime) -> list[tuple[dict, dict]]:
    family = db_conn.connect_family()
    try:
        out = []
        for app in app_repo.list_apps(family, status="active"):
            if not app["spec"].get("jobs") or app_code.read_code(app["id"]) is None:
                continue
            for job in app["spec"]["jobs"]:
                runs = app_repo.list_job_runs(family, app["id"], job["key"], limit=FAILS_TO_STOP)
                if due(app, job, runs, now):
                    out.append((app, job))
        return out
    finally:
        family.close()


# --- worker ----------------------------------------------------------------------------------------

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_busy: set[int] = set()


def _run_one(app: dict, job: dict) -> None:
    try:
        run_job(app, job["key"], app["owner_id"])
    except Exception:  # noqa: BLE001
        log.exception("jobs: %s/%s failed to run", app["id"], job["key"])
    finally:
        with _lock:
            _busy.discard(app["id"])


def check_now(pool: ThreadPoolExecutor | None = None) -> int:
    started = 0
    for app, job in due_jobs(datetime.now(config.TZ)):
        with _lock:
            if app["id"] in _busy or len(_busy) >= MAX_PARALLEL:
                continue
            _busy.add(app["id"])
        started += 1
        if pool is None:
            _run_one(app, job)
        else:
            pool.submit(_run_one, app, job)
    return started


def recover() -> int:
    """What a life that stopped mid-run left, made right before the first check: its runs without an end
    are ended as INTERRUPTED (else `due` would think them running and never start the job again), and
    its containers still there are removed (their tokens died with it). How many runs were ended."""
    family = db_conn.connect_family()
    try:
        ended = app_repo.end_unfinished_runs(family, INTERRUPTED)
    finally:
        family.close()
    if ended:
        log.info("jobs: %d runs cut short by a restart were ended", ended)
    try:
        containers.clean_up()
    except Exception:  # noqa: BLE001
        log.exception("jobs: removing leftover containers failed")
    return ended


def _loop(poll_seconds: float) -> None:
    try:
        recover()
    except Exception:  # noqa: BLE001
        log.exception("jobs: recovering after a restart failed")
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL, thread_name_prefix="life-app-job") as pool:
        while not _stop.is_set():
            try:
                check_now(pool)
            except Exception:  # noqa: BLE001
                log.exception("jobs check failed")
            _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = POLL_SECONDS) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-jobs-worker", daemon=True)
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
