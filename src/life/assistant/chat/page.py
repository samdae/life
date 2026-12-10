"""What the chat page shows: the member's last turns with what each needs to be drawn, and the
assistant's own messages among them. docs/impl/41-assistant-chat.md"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from life.assistant.builder import stages
from life.assistant.chat import attach, judging
from life.assistant.chat import repo as chat_repo
from life.assistant.suggest import nudge
from life.core import family as family_repo
from life.core.profile import repo as profile_repo
from life.tools.appkit import repo as app_repo

CHAT_TURNS_SHOWN = 20
NUDGE_DAYS = 14  # with no turn to start from, the assistant's messages of this many days
NUDGES_SHOWN = 30


def nudges_among(me, turns: list[dict]) -> tuple[dict[int, list[dict]], list[dict]]:
    """The assistant's messages among the chat's turns, by time (each before the first turn
    sent after it), from the first turn shown (or the last 14 days); they count as seen."""
    since = (turns[0]["created_at"] if turns
             else (datetime.now(timezone.utc) - timedelta(days=NUDGE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    shown = list(reversed(nudge.list_nudges(me, since=since, limit=NUDGES_SHOWN)))
    before: dict[int, list[dict]] = {}
    after: list[dict] = []
    for n in shown:
        turn = next((t for t in turns if t["created_at"] > n["created_at"]), None)
        if turn is None:
            after.append(n)
        else:
            before.setdefault(turn["id"], []).append(n)
    nudge.mark_seen(me, [n["id"] for n in shown if not n["seen_at"]])
    return before, after


def open_question_count(me) -> int:
    """How many of the benefits app's questions wait for an answer, for the notice above the talk."""
    return len(judging.open_questions(me))


def view(me) -> dict:
    """The values chat.html draws the talk from."""
    turns = list(reversed(chat_repo.list_chat_turns(me, limit=CHAT_TURNS_SHOWN)))
    asks, app_names = {}, {}
    for turn in turns:
        for a in turn.get("attachments") or []:
            a["gone"] = attach.path_of(a) is None
        reply = turn.get("reply") or {}
        if reply.get("ask_id"):
            asks[reply["ask_id"]] = chat_repo.get_ask(me, reply["ask_id"])
        for made in ((turn.get("applied") or {}).get("app_id"), (turn.get("applied") or {}).get("finished")):
            if made and made not in app_names:
                row = app_repo.get_app(me, made)
                app_names[made] = row["name"] if row else ""
    # a waiting turn that waits for an earlier unfinished one says so
    behind, pending = set(), False
    for t in turns:
        if t["status"] == "queued" and pending and not t.get("skip_wait"):
            behind.add(t["id"])
        pending = pending or t["status"] in ("queued", "running")
    nudges_before, nudges_after = nudges_among(me, turns)
    return {"turns": turns, "asks": asks, "app_names": app_names,
            "nudges_before": nudges_before, "nudges_after": nudges_after,
            "plans_built": {t["plan_turn"] for t in turns if t.get("plan_turn")},
            "stages": {t["id"]: stages.build_stage(t) for t in turns}, "behind": behind,
            "build_steps": stages.BUILD_STEPS, "profile_empty": not profile_repo.get_profile(me),
            "open_questions": open_question_count(me), "family_size": len(family_repo.list_members(me))}
