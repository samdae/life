"""The browse worker: one thread that takes the oldest queued task and does it in a headless browser.
docs/impl/47-assistant-browse.md

One task at a time (one browser on the PC). The row's progress and steps change as it goes, so the
page follows it; when it ends, the member gets a push.
"""

from __future__ import annotations

import logging
import threading

from life.assistant.browse import agent, repo
from life.core import config, push
from life.core import family as family_repo
from life.core.db import conn as db_conn
from life.core.llm.provider import LLMError, LLMProvider
from life.tools.toolkit.browser import Browser, BrowserError

log = logging.getLogger("life.browse")

TITLES = {"done": "브라우저 일을 끝냈어요", "stop": "브라우저 일을 끝내지 못했어요",
          "handoff": "브라우저 일: 직접 하실 단계예요", "limit": "브라우저 일이 너무 길어져 멈췄어요"}
FAILED = "브라우저 일을 하지 못했어요."


def _member_name(member_id: int) -> str:
    me = db_conn.connect_member(member_id)
    try:
        found = [m for m in family_repo.list_members(me) if m["id"] == member_id]
        return found[0]["name"] if found else "가족"
    finally:
        me.close()


def _push(member_id: int, task_id: int, title: str, body: str) -> None:
    try:
        me = db_conn.connect_member(member_id)
        try:
            push.send_push(me, {"title": title, "body": body[:300], "url": f"/browse/{task_id}",
                                "tag": f"browse-{task_id}"})
        finally:
            me.close()
    except Exception as exc:  # noqa: BLE001 - the page has the result anyway
        log.info("browse: push for task %s failed: %s", task_id, exc)


def run(family, task: dict, provider: LLMProvider | None = None, browser: Browser | None = None) -> None:
    tid = task["id"]

    def check() -> None:
        if repo.status_of(family, tid) != "running":
            raise agent.Stopped(tid)

    def on_step(steps: list[dict], progress: str) -> None:
        if repo.status_of(family, tid) != "running":
            raise agent.Stopped(tid)
        repo.set_values(family, tid, steps=steps, progress=progress)

    try:
        steps, result = agent.run_task(task, provider=provider, member=_member_name(task["member_id"]),
                                       browser=browser, on_step=on_step, check=check)
        repo.set_values(family, tid, steps=steps, result=result, status="done", progress=None,
                        finished_at=config.now_iso())
        _push(task["member_id"], tid, TITLES[result["kind"]], result["answer"] or task["goal"])
    except (agent.Stopped, repo.TaskGone):
        log.info("browse: task %s was stopped or deleted while it ran", tid)
    except Exception as exc:  # noqa: BLE001 - the page shows it
        log.warning("browse: task %s failed: %s", tid, exc, exc_info=not isinstance(exc, (BrowserError, LLMError)))
        if isinstance(exc, (BrowserError, LLMError)):
            message = f"{FAILED} {exc}"
        else:
            message = f"{FAILED} 잠시 뒤에 다시 맡겨 주세요."
        try:
            if repo.status_of(family, tid) == "running":
                repo.set_values(family, tid, status="error", error=message[:1000], progress=None,
                                finished_at=config.now_iso())
                _push(task["member_id"], tid, FAILED, task["goal"])
        except repo.TaskGone:
            pass


def process_next(provider: LLMProvider | None = None, browser: Browser | None = None) -> bool:
    family = db_conn.connect_family()
    try:
        task = repo.claim(family)
        if task is None:
            return False
        run(family, task, provider, browser)
        return True
    finally:
        family.close()


_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop(poll_seconds: float) -> None:
    try:
        family = db_conn.connect_family()
        try:
            repo.recover(family)
        finally:
            family.close()
    except Exception:  # noqa: BLE001
        log.exception("browse recovery failed")
    while not _stop.is_set():
        did = False
        try:
            did = process_next()
        except Exception:  # noqa: BLE001
            log.exception("browse worker iteration failed")
        if not did:
            _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = 2.0) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-browse", daemon=True)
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
