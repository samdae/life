"""먼저 말 거는 비서: what the member chose, and how often a message may go.

The choice is in the member's kv: how often (끄기, 가끔 2, 보통 4, 자주 7 a week) and which kinds.
From it and from how the member answered follow the week's cap, the bar an item must clear, the hour
of the day, and whether a message is due now. The rules themselves are told in nudge.py.

docs/impl/43-assistant-suggest.md
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timedelta

from life.core import config
from life.core.db import kv, util as db_util

KINDS = ("app_idea", "shared_app", "interest_news")
KIND_LABELS = {"app_idea": "새 앱 아이디어", "shared_app": "가족이 만든 앱", "interest_news": "관심 소식"}
# Kinds that were taken out (2026-12-10: 안 본 혜택, 앱 챙기기). A saved choice, an old page or an old
# row of nudge_items may still name them: they are read as nothing, never as an error.
REMOVED_KINDS = ("benefit", "app_care")
OTHER_KIND_LABEL = "제안"  # what a removed or unknown kind of an old row is called
LEVELS = {"off": 0, "sometimes": 2, "normal": 4, "often": 7}
LEVEL_LABELS = {"off": "끄기", "sometimes": "가끔", "normal": "보통", "often": "자주"}
DEFAULT_LEVEL = "normal"

KV_LEVEL = "nudge_level"
KV_KINDS = "nudge_kinds"
KV_LESS = "nudge_less"  # how many times 덜 자주 was pressed, less the answers since
KV_DAY = "nudge_day"  # the day the member's message was decided (sent or not)

FIRST_DAYS = 14
FIRST_CAP = 3
MAX_BACKOFF = 2
IGNORED_PER_STEP = 3
QUIET_FROM_HOUR = 21
FIRST_HOUR = 8
DEFAULT_SLOT = (8, 30)
SLOT_LAST_HOUR = 20
SLOT_MIN_TURNS = 5
THRESHOLD = 0.6
THRESHOLD_MIN, THRESHOLD_MAX = 0.5, 0.8


# --- the member's choice ---------------------------------------------------------------------------


def kind_label(kind: str) -> str:
    """What a kind is called. A removed or unknown one (an old row) gets a plain word."""
    return KIND_LABELS.get(kind, OTHER_KIND_LABEL)


def level_of(conn) -> str:
    level = kv.get(conn, KV_LEVEL)
    return level if level in LEVELS else DEFAULT_LEVEL


def kinds_of(conn) -> list[str]:
    """The kinds the member takes: all of them until they chose. Names that are no kind (a removed
    one in a choice saved before) are left out."""
    try:
        kinds = json.loads(kv.get(conn, KV_KINDS) or "null")
    except ValueError:
        kinds = None
    if not isinstance(kinds, list):
        return list(KINDS)
    return [k for k in KINDS if k in kinds]


def set_prefs(conn, *, level: str | None = None, kinds: list[str] | None = None) -> None:
    if level is not None:
        if level not in LEVELS:
            raise ValueError("level")
        kv.set(conn, KV_LEVEL, level)
        kv.set(conn, KV_LESS, "0")  # a level the member chose starts again from there
    if kinds is not None:
        # a removed kind (a page opened before it went) is dropped; anything else unknown is refused
        if not isinstance(kinds, list) or any(k not in KINDS and k not in REMOVED_KINDS for k in kinds):
            raise ValueError("kinds")
        kv.set(conn, KV_KINDS, json.dumps([k for k in KINDS if k in kinds]))


def less_steps(conn) -> int:
    """How many steps of 덜 자주 stand (each halves the week's cap)."""
    try:
        return max(0, int(kv.get(conn, KV_LESS) or 0))
    except ValueError:
        return 0


def step_less(conn) -> None:
    """덜 자주: one step fewer messages, at most MAX_BACKOFF steps."""
    kv.set(conn, KV_LESS, str(min(MAX_BACKOFF, less_steps(conn) + 1)))


def step_back(conn) -> None:
    """An answer (해 줘, 좋아요) takes one step of 덜 자주 back."""
    if less_steps(conn) > 0:
        kv.set(conn, KV_LESS, str(less_steps(conn) - 1))


def mark_decided(conn, today: date) -> None:
    """Today's message is decided, sent or not: nothing more is looked for today."""
    kv.set(conn, KV_DAY, today.isoformat())


# --- how often -------------------------------------------------------------------------------------


def ignored_streak(conn, today: date) -> int:
    """Messages in a row, newest first, the member left unanswered (a message of today does not
    count yet)."""
    streak = 0
    for row in conn.execute("SELECT day, answered_at FROM nudges ORDER BY id DESC LIMIT 20").fetchall():
        if row["day"] >= today.isoformat():
            continue
        if row["answered_at"]:
            break
        streak += 1
    return streak


def backoff(conn, today: date) -> int:
    return min(MAX_BACKOFF, less_steps(conn) + ignored_streak(conn, today) // IGNORED_PER_STEP)


def weekly_cap(conn, today: date) -> int:
    base = LEVELS[level_of(conn)]
    if base == 0:
        return 0
    first = conn.execute("SELECT MIN(day) FROM nudges").fetchone()[0]
    if first is None or (today - date.fromisoformat(first)).days < FIRST_DAYS:
        base = min(base, FIRST_CAP)
    return max(1, base >> backoff(conn, today))


def threshold(conn, today: date) -> float:
    """0.6 to start; answers in the last 30 days lower it, 관심 없어요 and silence raise it."""
    since = (today - timedelta(days=30)).isoformat()
    counts = Counter(r[0] for r in conn.execute(
        "SELECT i.reaction FROM nudge_items i JOIN nudges n ON n.id=i.nudge_id "
        "WHERE n.day>=? AND i.reaction IS NOT NULL", (since,)).fetchall())
    silent = conn.execute("SELECT COUNT(*) FROM nudges WHERE day>=? AND day<? AND kind='bundle' "
                          "AND answered_at IS NULL", (since, today.isoformat())).fetchone()[0]
    value = THRESHOLD - 0.02 * (counts["acted"] + counts["liked"]) + 0.03 * counts["dismissed"] + 0.02 * silent
    return round(min(THRESHOLD_MAX, max(THRESHOLD_MIN, value)), 3)


def send_slot(conn) -> tuple[int, int]:
    """(hour, minute): the hour the member chats most in the last 30 days, else 08:30."""
    member = db_util.member_of(conn)
    rows = conn.execute("SELECT created_at FROM chat_turns WHERE member_id=? ORDER BY id DESC LIMIT 200",
                        (member,)).fetchall() if member is not None else []
    hours = []
    for (created,) in rows:
        try:
            at = datetime.fromisoformat(str(created).replace("Z", "+00:00")).astimezone(config.TZ)
        except ValueError:
            continue
        if (datetime.now(config.TZ) - at).days <= 30 and FIRST_HOUR <= at.hour <= SLOT_LAST_HOUR:
            hours.append(at.hour)
    if len(hours) < SLOT_MIN_TURNS:
        return DEFAULT_SLOT
    return Counter(hours).most_common(1)[0][0], 0


def due(conn, now: datetime) -> str | None:
    """Why today's message may go now: 'intro', 'bundle'; None when not (or not now)."""
    today = now.date()
    if level_of(conn) == "off" or kv.get(conn, KV_DAY) == today.isoformat():
        return None
    if not FIRST_HOUR <= now.hour < QUIET_FROM_HOUR:
        return None
    if (now.hour, now.minute) < send_slot(conn):
        return None
    last = conn.execute("SELECT day, kind, answered_at FROM nudges ORDER BY id DESC LIMIT 1").fetchone()
    if last is None:
        return "intro"
    cap = weekly_cap(conn, today)
    if cap <= 0:
        return None
    week = conn.execute("SELECT COUNT(*) FROM nudges WHERE day>?",
                        ((today - timedelta(days=7)).isoformat(),)).fetchone()[0]
    if week >= cap:
        return None
    gap = max(1, round(7 / cap))
    if (today - date.fromisoformat(last["day"])).days < gap:
        return None
    if not kinds_of(conn):
        return None
    return "bundle"
