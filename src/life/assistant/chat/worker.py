"""The chat's worker: threads inside the server that answer waiting turns, 멈추기, and the push when
an app build is done. docs/impl/41-assistant-chat.md

A turn is claimed on the family's connection and answered on its member's own. While it is answered
its stop signal is in `_running`: 멈추기 sets it, the model call in flight is cut off
(life.core.llm.cancel) and the answer is dropped.
"""

from __future__ import annotations

import logging
import math
import threading
import time

from life.assistant.builder import stages
from life.assistant.chat import attach, turn as chat_turn
from life.assistant.chat import repo as chat_repo
from life.core import family as family_repo
from life.core import push
from life.core.db import conn as db_conn
from life.core.llm import cancel
from life.core.llm.provider import LLMCancelled, LLMProvider, get_provider

log = logging.getLogger("life.pipeline")

CHAT_WORKERS = 2  # a turn sent with 지금 보내기 is answered while an earlier one (an app build) runs
CLEANUP_SECONDS = 3600  # how often the worker deletes uploads older than attach.KEEP_DAYS

_running: dict[int, threading.Event] = {}  # turn id -> its stop signal, while a worker answers it
_running_lock = threading.Lock()


def stop_turn(me_conn, turn_id: int) -> bool:
    """멈추기: the turn ends now (stopped) and the model call it is in is cut off. False when the
    turn is not the member's or has finished."""
    if not chat_repo.stop_chat_turn(me_conn, turn_id):
        return False
    with _running_lock:
        event = _running.get(turn_id)
    if event is not None:
        event.set()
    return True


def _push_build(me_conn, turn_id: int, reply: dict) -> None:
    """A push when an app build has finished: its preview is ready (or it failed). The phone
    shows it unless the chat is open in front (sw.js, quiet_on)."""
    words = stages.done_words(reply.get("build"), reply.get("build_plan"), reply.get("build_error"))
    if words is None:
        return
    title, body = words
    try:
        push.send_push(me_conn, {"title": title, "body": body, "url": f"/chat#turn-{turn_id}",
                                 "tag": f"build-{turn_id}", "quiet_on": "/chat"})
    except Exception as exc:  # noqa: BLE001 - the answer is stored; a push is only a nudge
        log.warning("chat: build push failed: %s", exc)


def process_next(provider: LLMProvider | None = None) -> bool:
    """Answer the oldest waiting turn that may start, of any member, on that member's own
    connection. A turn stopped while it runs keeps its stop: its answer is dropped."""
    family = db_conn.connect_family()
    try:
        turn = chat_repo.claim_next_chat_turn(family)
    finally:
        family.close()
    if turn is None:
        return False
    event = threading.Event()
    with _running_lock:
        _running[turn["id"]] = event
    me = db_conn.connect_member(turn["member_id"])
    try:
        try:
            with cancel.watching(event):
                # the server's own provider is a real model: it gets chat.json with every key required
                reply = chat_turn.reply_to(me, turn, provider or get_provider(), strict=provider is None)
                cancel.check()
            if chat_repo.finish_chat_turn(me, turn["id"], reply=reply):
                _push_build(me, turn["id"], reply)
        except LLMCancelled:
            log.info("chat turn %s stopped by the member", turn["id"])
        except Exception as exc:  # noqa: BLE001 - one failed turn must not stop the worker
            if event.is_set():
                log.info("chat turn %s stopped by the member (%s)", turn["id"], type(exc).__name__)
            else:
                log.exception("chat turn %s failed", turn["id"])
                chat_repo.finish_chat_turn(me, turn["id"], error=f"답을 만들지 못했어요: {exc}")
        return True
    finally:
        with _running_lock:
            _running.pop(turn["id"], None)
        me.close()


# --- the threads -------------------------------------------------------------------------------------

_lock = threading.Lock()
_threads: list[threading.Thread] = []
_stop = threading.Event()


def _loop(poll_seconds: float, cleans: bool) -> None:
    next_cleanup = 0.0 if cleans else math.inf
    while not _stop.is_set():
        did = False
        if time.monotonic() >= next_cleanup:
            next_cleanup = time.monotonic() + CLEANUP_SECONDS
            try:
                removed = attach.cleanup()
                if removed:
                    log.info("chat: deleted %d old uploads", removed)
            except Exception:  # noqa: BLE001
                log.exception("upload cleanup failed")
        try:
            did = process_next()
        except Exception:  # noqa: BLE001
            log.exception("chat worker iteration failed")
        if not did:
            _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = 1.0, workers: int = CHAT_WORKERS) -> None:
    """CHAT_WORKERS threads; the first one also deletes old uploads."""
    global _threads
    with _lock:
        if any(t.is_alive() for t in _threads):
            return
        _stop.clear()
        _threads = [threading.Thread(target=_loop, args=(poll_seconds, n == 0), name=f"life-chat-worker-{n + 1}",
                                     daemon=True) for n in range(max(1, workers))]
        for t in _threads:
            t.start()


def stop_worker(timeout: float = 5.0) -> None:
    global _threads
    with _lock:
        threads = list(_threads)
        _stop.set()
    with _running_lock:
        for event in _running.values():
            event.set()  # a model call in flight would hold the join for minutes
    for t in threads:
        t.join(timeout)
    with _lock:
        _threads = []


def requeue_stale() -> None:
    """The workers live in this process, so a question or chat turn still marked as running at
    start-up belongs to a server that is gone."""
    family = db_conn.connect_family()
    try:
        chat_repo.requeue_stale_chat_turns(family, older_than_minutes=0)
        members = family_repo.list_members(family)
    finally:
        family.close()
    for m in members:
        me = db_conn.connect_member(m["id"])
        try:
            chat_repo.requeue_stale_asks(me, older_than_minutes=0)
        finally:
            me.close()
