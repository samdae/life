"""먼저 말 거는 비서: the assistant writes to a member first. See docs/APP_CONTAINER.md 7 and
docs/IMPLEMENTATION.md "먼저 말 거는 비서".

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
message is due, code gathers candidates (a shared app someone made, a benefit not looked at, an
app to look after), and one model call (Codex) keeps the member's interests, adds app ideas from
what the member keeps asking, picks and words the items. If the call fails the code's own words go.
The message goes to the member's chat and as a push.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from life.core import config
from life.tools.appkit import project
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.core.db import kv, util as db_util
from life.tools.appkit import repo as app_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo
from life.core.llm.provider import LLMProvider, get_provider, load_schema, render_prompt
from life.core.evidence import quote_in_text

log = logging.getLogger("life.pipeline")

KINDS = ("app_idea", "shared_app", "benefit", "app_care", "interest_news")
KIND_LABELS = {"app_idea": "새 앱 아이디어", "shared_app": "가족이 만든 앱", "benefit": "정부 혜택",
               "app_care": "앱 챙기기", "interest_news": "관심 소식"}
NEWS_STRENGTH = 0.6  # interests this strong get news looked up
NEWS_TOPICS = 3
NEWS_DAYS = 2
LEVELS = {"off": 0, "sometimes": 2, "normal": 4, "often": 7}
LEVEL_LABELS = {"off": "끄기", "sometimes": "가끔", "normal": "보통", "often": "자주"}
DEFAULT_LEVEL = "normal"
REACTIONS = ("acted", "liked", "dismissed")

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
MUTE_DAYS = 30
REPEAT_DAYS = 7
MAX_ITEMS = 3
MAX_IDEAS = 2
MAX_INTERESTS = 8
SAID_DAYS = 30
SAID_MAX = 60
SAID_CHARS = 200
SHARED_APP_DAYS = 14
IDLE_DAYS = 14
FINISH_SHARE = 0.9
POLL_SECONDS = 600

INTRO_TEXT = ("{name}님, 가끔 제가 먼저 찾아와서 도움이 될 만한 걸 알려 드려도 될까요? "
              "하루에 한 번 넘지 않게, 반응을 보고 줄일게요.")


# --- settings --------------------------------------------------------------------------------------


def level_of(conn) -> str:
    level = kv.get(conn, KV_LEVEL)
    return level if level in LEVELS else DEFAULT_LEVEL


def kinds_of(conn) -> list[str]:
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
        if not isinstance(kinds, list) or any(k not in KINDS for k in kinds):
            raise ValueError("kinds")
        kv.set(conn, KV_KINDS, json.dumps([k for k in KINDS if k in kinds]))


def _less(conn) -> int:
    try:
        return max(0, int(kv.get(conn, KV_LESS) or 0))
    except ValueError:
        return 0


# --- what was sent ---------------------------------------------------------------------------------


def _nudge(row) -> dict:
    return dict(row)


def list_nudges(conn, *, since: str | None = None, limit: int = 50) -> list[dict]:
    """Newest first, each with its items."""
    if since is None:
        rows = conn.execute("SELECT * FROM nudges ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM nudges WHERE created_at>=? ORDER BY id DESC LIMIT ?",
                            (since, limit)).fetchall()
    out = [_nudge(r) for r in rows]
    for n in out:
        n["items"] = [dict(r) for r in conn.execute(
            "SELECT * FROM nudge_items WHERE nudge_id=? ORDER BY id", (n["id"],)).fetchall()]
    return out


def get_nudge(conn, nudge_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM nudges WHERE id=?", (nudge_id,)).fetchone()
    if row is None:
        return None
    n = _nudge(row)
    n["items"] = [dict(r) for r in conn.execute(
        "SELECT * FROM nudge_items WHERE nudge_id=? ORDER BY id", (nudge_id,)).fetchall()]
    return n


def unseen(conn, today: date) -> dict | None:
    """The newest message of today or yesterday the member has not opened in the chat."""
    since = (today - timedelta(days=1)).isoformat()
    row = conn.execute("SELECT * FROM nudges WHERE seen_at IS NULL AND day>=? ORDER BY id DESC LIMIT 1",
                       (since,)).fetchone()
    return get_nudge(conn, row["id"]) if row else None


def mark_seen(conn, ids: list[int]) -> None:
    if ids:
        conn.executemany("UPDATE nudges SET seen_at=? WHERE id=? AND seen_at IS NULL",
                         [(config.now_iso(), i) for i in ids])
        conn.commit()


def _save(conn, *, day: str, kind: str, intro: str, items: list[dict]) -> int:
    cur = conn.execute("INSERT INTO nudges (day, kind, intro, created_at) VALUES (?, ?, ?, ?)",
                       (day, kind, intro, config.now_iso()))
    nudge_id = cur.lastrowid
    for it in items:
        conn.execute(
            "INSERT INTO nudge_items (nudge_id, kind, topic, title, body, why, say, url, score) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (nudge_id, it["kind"], it["topic"], it["title"], it["body"], it.get("why") or "",
             it.get("say"), it.get("url"), float(it["score"])))
    conn.commit()
    return nudge_id


def react(conn, item_id: int, reaction: str) -> dict | None:
    """The member's answer to one item. None when the item is not theirs."""
    if reaction not in REACTIONS:
        raise ValueError("reaction")
    row = conn.execute("SELECT * FROM nudge_items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return None
    now = config.now_iso()
    conn.execute("UPDATE nudge_items SET reaction=?, reacted_at=? WHERE id=?", (reaction, now, item_id))
    conn.execute("UPDATE nudges SET answered_at=COALESCE(answered_at, ?), seen_at=COALESCE(seen_at, ?) "
                 "WHERE id=?", (now, now, row["nudge_id"]))
    conn.commit()
    if reaction in ("acted", "liked") and _less(conn) > 0:
        kv.set(conn, KV_LESS, str(_less(conn) - 1))
    return dict(row) | {"reaction": reaction}


def less_often(conn, nudge_id: int | None = None) -> dict:
    """덜 자주: one step fewer messages. Returns the week's cap after it."""
    kv.set(conn, KV_LESS, str(min(MAX_BACKOFF, _less(conn) + 1)))
    if nudge_id is not None:
        now = config.now_iso()
        conn.execute("UPDATE nudges SET answered_at=COALESCE(answered_at, ?) WHERE id=?", (now, nudge_id))
        conn.commit()
    return {"cap": weekly_cap(conn, config.today_local())}


def answer_intro(conn, nudge_id: int, level: str) -> None:
    set_prefs(conn, level=level)
    now = config.now_iso()
    conn.execute("UPDATE nudges SET answered_at=COALESCE(answered_at, ?), seen_at=COALESCE(seen_at, ?) "
                 "WHERE id=? AND kind='intro'", (now, now, nudge_id))
    conn.commit()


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
    return min(MAX_BACKOFF, _less(conn) + ignored_streak(conn, today) // IGNORED_PER_STEP)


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


# --- candidates ------------------------------------------------------------------------------------


def _muted(conn, today: date) -> set[str]:
    since = (today - timedelta(days=MUTE_DAYS)).isoformat()
    return {r[0] for r in conn.execute(
        "SELECT i.topic FROM nudge_items i JOIN nudges n ON n.id=i.nudge_id "
        "WHERE i.reaction='dismissed' AND n.day>=?", (since,)).fetchall()}


def _recent_topics(conn, today: date) -> set[str]:
    since = (today - timedelta(days=REPEAT_DAYS)).isoformat()
    return {r[0] for r in conn.execute(
        "SELECT i.topic FROM nudge_items i JOIN nudges n ON n.id=i.nudge_id WHERE n.day>=?", (since,)).fetchall()}


def _ever_topics(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT topic FROM nudge_items").fetchall()}


def _days_since(iso: str | None, today: date) -> int | None:
    if not iso:
        return None
    try:
        at = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is not None:
        at = at.astimezone(config.TZ)
    return (today - at.date()).days


def _shared_apps(conn, today: date, member: int | None) -> list[dict]:
    out = []
    names = {m["id"]: m["name"] for m in family_repo.list_members(conn)}
    for app in app_repo.list_apps(conn, status="active"):
        if not app.get("shared") or app.get("owner_id") == member:
            continue
        age = _days_since(app.get("created_at"), today)
        if age is None or age > SHARED_APP_DAYS:
            continue
        who = names.get(app.get("owner_id"), "가족")
        out.append({"kind": "shared_app", "topic": f"shared:{app['id']}", "url": f"/apps/{app['id']}",
                    "title": f"{who}님이 만든 '{app['name']}' 앱이 있어요",
                    "body": f"{who}님이 가족과 같이 쓰려고 '{app['name']}' 앱을 만들었어요. 한번 열어 보세요.",
                    "facts": f"{who}님이 {age}일 전에 '{app['name']}' 앱을 만들어 가족과 같이 쓰기로 함",
                    "score": 0.7})
    return out


def _benefits(conn, today: date) -> list[dict]:
    briefing = benefit_repo.get_briefing(conn, kind="daily")
    if briefing is None:
        return []
    states = benefit_repo.get_item_states(conn)
    out = []
    for section in (briefing.get("body") or {}).get("sections") or []:
        if section.get("id") not in ("urgent", "ongoing", "changed"):
            continue
        for e in section.get("entries") or []:
            if e.get("verdict") != "해당" or e.get("fresh") or e.get("grade") not in (1, None):
                continue
            if states.get(e.get("item_id")):
                continue
            score = 0.5 + 0.08 * (int(e.get("importance") or 2) - 1)
            due_s = e.get("due")
            days = None
            if due_s:
                try:
                    days = (date.fromisoformat(due_s) - today).days
                except ValueError:
                    days = None
            if days is not None and 0 <= days <= 30:
                score += 0.15
            facts = f"받을 수 있다고 판정한 혜택 '{e.get('title')}': {e.get('headline') or ''}"
            if days is not None and days >= 0:
                facts += f" / 신청 기한 {due_s} (D-{days})"
            facts += " / 아직 열어 보거나 표시하지 않음"
            out.append({"kind": "benefit", "topic": f"benefit:{e['item_id']}", "url": f"/items/{e['item_id']}",
                        "title": (e.get("headline") or e.get("title") or "")[:40],
                        "body": f"받을 수 있는 혜택인데 아직 안 보셨어요: {e.get('title')}"
                                + (f" (신청 기한 {due_s})" if days is not None and days >= 0 else ""),
                        "facts": facts, "score": min(score, 0.9)})
    out.sort(key=lambda c: -c["score"])
    return out[:4]


def _app_care(conn, today: date, member: int | None) -> list[dict]:
    out = []
    for app in app_repo.list_apps(conn, status="active"):
        if app.get("owner_id") != member:
            continue
        records = app_repo.list_records(conn, app["id"])
        if not records:
            continue
        done = project.progress(app, records)
        if done and done["total"] >= 3 and done["done"] / done["total"] >= FINISH_SHARE:
            out.append({"kind": "app_care", "topic": f"care:finish:{app['id']}", "say": f"{app['name']} 마무리해 줘",
                        "title": f"'{app['name']}' 거의 끝났어요",
                        "body": f"{done['total']}개 중 {done['done']}개를 마쳤어요. 마무리하고 정리해 둘까요?",
                        "facts": f"'{app['name']}' 앱 {done['total']}개 중 {done['done']}개 완료", "score": 0.65})
            continue
        last = max((r.get("updated_at") or r.get("created_at") or "") for r in records)
        idle = _days_since(last, today)
        nxt = project.next_due(app, records, today)
        left = (done["total"] - done["done"]) if done else 0
        if idle is not None and idle >= IDLE_DAYS and (nxt or left):
            bits = []
            if nxt:
                bits.append(f"다음 일 '{nxt['title']}' {nxt['date']}")
            if left:
                bits.append(f"남은 일 {left}개")
            out.append({"kind": "app_care", "topic": f"care:idle:{app['id']}", "url": f"/apps/{app['id']}",
                        "title": f"'{app['name']}' {idle}일째 기록이 없어요",
                        "body": " · ".join(bits) + ". 한번 볼까요?",
                        "facts": f"'{app['name']}' 앱 마지막 기록 {idle}일 전, " + ", ".join(bits), "score": 0.55})
    return out


def _news(query: str, days: int) -> list[dict]:
    from life.tools.toolkit import sources

    return sources.google_news(query, days=days, limit=5)


def _interest_news(conn, today: date) -> list[dict]:
    """News on the member's strongest interests (found in their chats): the freshest article per
    interest, one item each (topic news:<interest>, so a dismissed interest stays quiet 30 days)."""
    out = []
    for i in [i for i in interests(conn) if i["strength"] >= NEWS_STRENGTH][:NEWS_TOPICS]:
        try:
            found = _news(i["topic"], NEWS_DAYS)
        except Exception as exc:  # noqa: BLE001 - no news today is fine
            log.info("nudge: news for %r failed: %s", i["topic"], exc)
            continue
        found = [a for a in found if a.get("title") and a.get("url")]
        if not found:
            continue
        a = found[0]
        out.append({"kind": "interest_news", "topic": f"news:{i['topic']}", "url": a["url"],
                    "title": _clip(a["title"], 60),
                    "body": f"'{i['topic']}' 새 소식이에요" + (f" ({a['source']})" if a.get("source") else "")
                            + (f" 외 {len(found) - 1}건" if len(found) > 1 else "") + ".",
                    "facts": f"관심사 '{i['topic']}'(\"{_clip(i['quote'], 40)}\") 최근 뉴스: "
                             + " / ".join(_clip(x["title"], 50) for x in found[:3]),
                    "score": round(0.5 + 0.2 * i["strength"], 2)})
    return out


def candidates(conn, today: date, kinds: list[str]) -> list[dict]:
    member = db_util.member_of(conn)
    found: list[dict] = []
    if "shared_app" in kinds:
        found += _shared_apps(conn, today, member)
    if "benefit" in kinds:
        found += _benefits(conn, today)
    if "app_care" in kinds:
        found += _app_care(conn, today, member)
    if "interest_news" in kinds:
        skip_first = _muted(conn, today) | _recent_topics(conn, today)
        found += [c for c in _interest_news(conn, today) if c["topic"] not in skip_first]
    skip = _muted(conn, today) | _recent_topics(conn, today)
    ever = _ever_topics(conn)
    out = []
    for c in found:
        if c["topic"] in skip:
            continue
        if c["kind"] == "shared_app" and c["topic"] in ever:
            continue  # told once is enough
        out.append(c)
    return out


# --- the model's part ------------------------------------------------------------------------------


def _said(conn, today: date) -> list[str]:
    member = db_util.member_of(conn)
    rows = conn.execute("SELECT message, created_at FROM chat_turns WHERE member_id=? AND message<>'' "
                        "ORDER BY id DESC LIMIT ?", (member, SAID_MAX)).fetchall() if member is not None else []
    out = []
    for message, created in rows:
        age = _days_since(created, today)
        if age is not None and age <= SAID_DAYS:
            out.append(str(message)[:SAID_CHARS].replace("\n", " "))
    return list(reversed(out))


def interests(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT topic, strength, quote, updated_at FROM member_interests ORDER BY strength DESC").fetchall()]


def _save_interests(conn, rows: list[dict], said: str) -> None:
    keep = []
    for r in rows[:MAX_INTERESTS]:
        topic = str(r.get("topic") or "").strip()[:30]
        quote = str(r.get("quote") or "").strip()
        if not topic or len(quote) < 4 or not quote_in_text(quote, said):
            continue
        keep.append((topic, max(0.0, min(1.0, float(r.get("strength") or 0))), quote[:200], config.now_iso()))
    if not keep:
        return
    conn.execute("DELETE FROM member_interests")
    conn.executemany("INSERT OR REPLACE INTO member_interests (topic, strength, quote, updated_at) "
                     "VALUES (?, ?, ?, ?)", keep)
    conn.commit()


def _feedback_text(conn, today: date) -> str:
    since = (today - timedelta(days=30)).isoformat()
    lines = []
    for n in list_nudges(conn, limit=10):
        if n["day"] < since or n["kind"] != "bundle":
            continue
        for it in n["items"]:
            said = {"acted": "해 줘를 누름", "liked": "좋아요", "dismissed": "관심 없어요"}.get(it["reaction"] or "",
                                                                                  "반응 없음")
            lines.append(f"- {n['day']} [{KIND_LABELS.get(it['kind'], it['kind'])}] {it['title']} → {said}")
    return "\n".join(lines) if lines else "없음"


def _apps_text(conn) -> str:
    rows = app_repo.list_apps(conn, status=None)
    return "\n".join(f"- {a['name']} ({'쓰는 중' if a['status'] == 'active' else '끝남'})" for a in rows) or "없음"


def _clip(text: Any, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _model_pick(conn, provider: LLMProvider, today: date, name: str, kinds: list[str],
                found: list[dict]) -> tuple[list[dict], str | None]:
    from life.assistant.chat.chat import _profile_lines  # the chat's own profile lines

    said_rows = _said(conn, today)
    said = "\n".join(said_rows)
    muted = sorted(_muted(conn, today) | _recent_topics(conn, today))
    prompt = render_prompt(
        "nudge", member=name, today=today.isoformat(), kinds=", ".join(KIND_LABELS[k] for k in kinds),
        profile_lines=_profile_lines(profile_repo.get_profile(conn)), apps=_apps_text(conn),
        said="\n".join(f"- {s}" for s in said_rows) or "없음",
        interests="\n".join(f"- {i['topic']} ({i['strength']:.1f}): \"{i['quote']}\"" for i in interests(conn)) or "없음",
        feedback=_feedback_text(conn, today), muted=", ".join(muted) or "없음",
        candidates="\n".join(f"- c{n}: [{KIND_LABELS[c['kind']]}] {c['facts']}" for n, c in enumerate(found, 1))
        or "없음")
    data = provider.run("nudge", prompt, schema=load_schema("nudge"), tier="mid").data
    _save_interests(conn, data.get("interests") or [], said)

    ideas = []
    if "app_idea" in kinds:
        skip = _muted(conn, today) | _ever_topics(conn)
        for idea in (data.get("ideas") or [])[:MAX_IDEAS]:
            topic = "app:" + _clip(str(idea.get("topic") or "").removeprefix("app:"), 20)
            quote = str(idea.get("quote") or "").strip()
            say = _clip(idea.get("say"), 200)
            if topic == "app:" or topic in skip or not say or len(quote) < 4 or not quote_in_text(quote, said):
                ideas.append(None)
                continue
            ideas.append({"kind": "app_idea", "topic": topic, "say": say, "title": _clip(idea.get("title"), 40),
                          "body": _clip(idea.get("body"), 120), "score": float(idea.get("score") or 0)})
    picked, seen = [], set()
    for p in data.get("picks") or []:
        ref = str(p.get("ref") or "").strip().lower()
        base = None
        try:
            if ref.startswith("c"):
                base = found[int(ref[1:]) - 1]
            elif ref.startswith("i"):
                base = ideas[int(ref[1:]) - 1]
        except (ValueError, IndexError):
            base = None
        if base is None or base["topic"] in seen:
            continue
        seen.add(base["topic"])
        model = max(0.0, min(1.0, float(p.get("score") or 0)))
        picked.append({**base, "title": _clip(p.get("title"), 40) or base["title"],
                       "body": _clip(p.get("body"), 120) or base["body"], "why": _clip(p.get("why"), 50),
                       "score": round((model + base["score"]) / 2, 3)})
    return picked, _clip(data.get("intro"), 60) or None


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
        conn.execute("UPDATE nudges SET pushed=1 WHERE id=?", (nudge_id,))
        conn.commit()


def run(conn, now: datetime, provider: LLMProvider | None = None, *, force: bool = False) -> dict:
    """Send the member's message when it is due (force: whenever it may go at all today)."""
    today = now.date()
    why = due(conn, now)
    if why is None and force and level_of(conn) != "off":
        why = "intro" if conn.execute("SELECT 1 FROM nudges LIMIT 1").fetchone() is None else "bundle"
    if why is None:
        return {"skipped": "not_due"}
    kv.set(conn, KV_DAY, today.isoformat())
    name = _name(conn)
    if why == "intro":
        intro = INTRO_TEXT.format(name=name)
        nudge_id = _save(conn, day=today.isoformat(), kind="intro", intro=intro, items=[])
        _push(conn, nudge_id, intro, [])
        return {"sent": "intro", "id": nudge_id}

    kinds = kinds_of(conn)
    found = candidates(conn, today, kinds)
    picked: list[dict] = []
    intro = None
    try:
        picked, intro = _model_pick(conn, provider or get_provider(), today, name, kinds, found)
    except Exception as exc:  # noqa: BLE001 - the code's own candidates and words still go
        log.warning("nudge: model call failed for member %s: %s", db_util.member_of(conn), exc)
        picked = [{**c, "why": ""} for c in found]
    bar = threshold(conn, today)
    picked = sorted((p for p in picked if p["score"] >= bar), key=lambda p: -p["score"])[:MAX_ITEMS]
    if not picked:
        return {"skipped": "nothing_good", "candidates": len(found), "threshold": bar}
    intro = intro or f"{name}님, 오늘 찾아온 게 {len(picked)}가지 있어요."
    nudge_id = _save(conn, day=today.isoformat(), kind="bundle", intro=intro, items=picked)
    _push(conn, nudge_id, intro, picked)
    return {"sent": "bundle", "id": nudge_id, "items": len(picked), "threshold": bar}


def history_text(conn, since: str | None) -> str:
    """What the assistant said first since `since`, for the chat's prompt."""
    lines = []
    for n in reversed(list_nudges(conn, since=since, limit=5)):
        lines.append(f"비서(먼저 보냄, {n['day']}): {n['intro']}")
        for it in n["items"]:
            lines.append(f"  - {it['title']}: {it['body']}" + (f" (해 줘 = \"{it['say']}\")" if it.get("say") else ""))
    return "\n".join(lines)


def check_now(provider: LLMProvider | None = None) -> dict:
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
