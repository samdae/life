"""먼저 말 거는 비서: the assistant writes to a member first. docs/impl/43-assistant-suggest.md

How often matters most (the user, 2026-12-10). The rules, from ChatGPT Pulse and Google CC (one
bundle a day at most) and the studies on proactive assistants (too often and people stop liking
it; adapt per person and back off when ignored):

- At most one message a day, holding 1-3 items, and at most `weekly_cap` a week: 가끔 2, 보통 4,
  자주 7; 3 in the first two weeks. Each "덜 자주" and every three bundles left unanswered halve it
  (at most twice, never below once a week); an answer (해 줘, 좋아요) takes one step back.
- Between two messages at least 7 / cap days (rounded).
- Never 21:00-08:00. The member's slot is the hour they chat most (last 30 days), else 08:30.
- An item must clear the member's threshold (0.6, lower after answers, higher after 관심 없어요 and
  silence); 관심 없어요 rests its topic for 30 days; a topic is not brought up again within 7 days.
- Urgent things (deadlines) are not here: the app reminders send those on their own.

The first message only asks whether the member wants this (no model call). Then on a day a
message is due, code gathers candidates (a shared app someone made, news on the member's
interests), and one model call (Codex) keeps the member's interests, adds app ideas from what the
member keeps asking, picks and words the items. If the call fails the code's own words go.
The message goes to the member's chat and as a push.

Only what the owner should know is brought up (the user, 2026-12-10): benefits not looked at and
apps not used lately were kinds once (`benefit`, `app_care`) and are gone. The benefits and an
app's progress are the briefing's. Old rows and saved choices may still name them
(prefs.REMOVED_KINDS).

This module is the run for one member and the server's worker. It is also the door of the domain:
the briefing (unseen), the chat (list_nudges, mark_seen, history_text) and tests that seed a message
find the names they use here. The parts: prefs (the member's choice, how often), repo (the tables,
the member's answers), candidates and news (what code finds), pick (the model's call).
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from life.assistant.suggest import candidates, pick, prefs, repo
from life.core import config
from life.core import family as family_repo
from life.core.db import conn as db_conn
from life.core.db import util as db_util
from life.core.llm.provider import LLMProvider, get_provider

# The names other domains use, kept on this module (each lives in the part that owns it).
from life.assistant.suggest.prefs import (  # noqa: F401
    KIND_LABELS, KINDS, LEVEL_LABELS, LEVELS, REMOVED_KINDS, THRESHOLD, due, ignored_streak, kind_label, kinds_of,
    level_of, set_prefs, threshold, weekly_cap,
)
from life.assistant.suggest.repo import (  # noqa: F401
    REACTIONS, answer_intro, get_nudge, history_text, interests, less_often, list_nudges, mark_seen, react, unseen,
)

log = logging.getLogger("life.pipeline")

MAX_ITEMS = 3
POLL_SECONDS = 600

INTRO_TEXT = ("{name}님, 가끔 제가 먼저 찾아와서 도움이 될 만한 걸 알려 드려도 될까요? "
              "하루에 한 번 넘지 않게, 반응을 보고 줄일게요.")

_save = repo.save  # the old name: a test seeds a message with it


# --- one member ------------------------------------------------------------------------------------


def _name(conn) -> str:
    member = db_util.member_of(conn)
    m = family_repo.get_member(conn, member) if member is not None else None
    return (m or {}).get("name") or "회원"


def _push(conn, nudge_id: int, intro: str, items: list[dict]) -> None:
    from life.core.push import PUSH_LINES, clip, send_push  # imported late like remind.py does

    body = "\n".join([intro] + [clip(f"· {it['title']}") for it in items][: PUSH_LINES - 1])
    try:
        sent = send_push(conn, {"title": "life 비서", "body": body, "url": f"/chat#nudge-{nudge_id}",
                                "tag": "nudge"})
    except Exception as exc:  # noqa: BLE001 - the message is in the chat either way
        log.warning("nudge push failed: %s", exc)
        return
    if sent.get("sent"):
        repo.mark_pushed(conn, nudge_id)


def run(conn, now: datetime, provider: LLMProvider | None = None, *, force: bool = False) -> dict:
    """Send the member's message when it is due (force: whenever it may go at all today)."""
    today = now.date()
    why = prefs.due(conn, now)
    if why is None and force and prefs.level_of(conn) != "off":
        why = "bundle" if repo.any_sent(conn) else "intro"
    if why is None:
        return {"skipped": "not_due"}
    prefs.mark_decided(conn, today)
    name = _name(conn)
    if why == "intro":
        intro = INTRO_TEXT.format(name=name)
        nudge_id = repo.save(conn, day=today.isoformat(), kind="intro", intro=intro, items=[])
        _push(conn, nudge_id, intro, [])
        return {"sent": "intro", "id": nudge_id}

    kinds = prefs.kinds_of(conn)
    found = candidates.gather(conn, today, kinds)
    picked: list[dict] = []
    intro = None
    try:
        picked, intro = pick.pick(conn, provider or get_provider(), today, name, kinds, found)
    except Exception as exc:  # noqa: BLE001 - the code's own candidates and words still go
        log.warning("nudge: model call failed for member %s: %s", db_util.member_of(conn), exc)
        picked = [{**c, "why": ""} for c in found]
    bar = prefs.threshold(conn, today)
    picked = sorted((p for p in picked if p["score"] >= bar), key=lambda p: -p["score"])[:MAX_ITEMS]
    if not picked:
        return {"skipped": "nothing_good", "candidates": len(found), "threshold": bar}
    intro = intro or f"{name}님, 오늘 찾아온 게 {len(picked)}가지 있어요."
    nudge_id = repo.save(conn, day=today.isoformat(), kind="bundle", intro=intro, items=picked)
    _push(conn, nudge_id, intro, picked)
    return {"sent": "bundle", "id": nudge_id, "items": len(picked), "threshold": bar}


def check_now(provider: LLMProvider | None = None) -> dict:
    """run() for every member of the family: {member id: what it said}."""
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
            out[member_id] = run(conn, now, provider)
        except Exception:  # noqa: BLE001 - one member's failure must not keep the others' back
            log.exception("nudge failed for member %s", member_id)
        finally:
            conn.close()
    return out


# --- worker ----------------------------------------------------------------------------------------

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()


def _loop(poll_seconds: float) -> None:
    while not _stop.is_set():
        try:
            check_now()
        except Exception:  # noqa: BLE001
            log.exception("nudge check failed")
        _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = POLL_SECONDS) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-nudge-worker", daemon=True)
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
