"""먼저 말 거는 비서: the one model call of a message (task `nudge`, prompts/nudge.md).

The model reads the member's profile, apps, what they wrote in the chat lately, their interests,
how they answered before and the candidates code found. It gives back the interests anew (each kept
only with a quote the member really wrote), ideas for new apps (from asks that keep coming back,
quote checked), the picks with their words, and the first sentence.

docs/impl/43-assistant-suggest.md
"""

from __future__ import annotations

from datetime import date, timedelta

from life.assistant.suggest import prefs, repo, util
from life.core import family as family_repo
from life.core.db import util as db_util
from life.core.evidence import quote_in_text
from life.core.llm.provider import LLMProvider, load_schema, render_prompt
from life.core.profile import repo as profile_repo
from life.core.profile import text as profile_text
from life.tools.appkit import repo as app_repo

MAX_IDEAS = 2
MAX_INTERESTS = 8
SAID_DAYS = 30
SAID_MAX = 60
SAID_CHARS = 200

REACTION_WORDS = {"acted": "해 줘를 누름", "liked": "좋아요", "dismissed": "관심 없어요"}


def said(conn, today: date) -> list[str]:
    """What the member wrote in the chat in the last SAID_DAYS, oldest first, each cut short."""
    member = db_util.member_of(conn)
    rows = conn.execute("SELECT message, created_at FROM chat_turns WHERE member_id=? AND message<>'' "
                        "ORDER BY id DESC LIMIT ?", (member, SAID_MAX)).fetchall() if member is not None else []
    out = []
    for message, created in rows:
        age = util.days_since(created, today)
        if age is not None and age <= SAID_DAYS:
            out.append(str(message)[:SAID_CHARS].replace("\n", " "))
    return list(reversed(out))


def save_interests(conn, rows: list[dict], said_text: str) -> None:
    """Keep the model's list of interests: only those whose quote is in what the member wrote. An
    empty result leaves the old list as it is."""
    keep = []
    for r in rows[:MAX_INTERESTS]:
        topic = str(r.get("topic") or "").strip()[:30]
        quote = str(r.get("quote") or "").strip()
        if not topic or len(quote) < 4 or not quote_in_text(quote, said_text):
            continue
        keep.append((topic, max(0.0, min(1.0, float(r.get("strength") or 0))), quote[:200]))
    if keep:
        repo.replace_interests(conn, keep)


def feedback_text(conn, today: date) -> str:
    """The last bundles and how the member answered each item, for the prompt."""
    since = (today - timedelta(days=30)).isoformat()
    lines = []
    for n in repo.list_nudges(conn, limit=10):
        if n["day"] < since or n["kind"] != "bundle":
            continue
        for it in n["items"]:
            answer = REACTION_WORDS.get(it["reaction"] or "", "반응 없음")
            lines.append(f"- {n['day']} [{prefs.kind_label(it['kind'])}] {it['title']} → {answer}")
    return "\n".join(lines) if lines else "없음"


def apps_text(conn) -> str:
    """The apps the member sees. One another member made says so: written as "쓰는 중" like the
    member's own, the model took the 가족이 만든 앱 candidate for one they already used and dropped
    it (2026-12-10)."""
    member = db_util.member_of(conn)
    names = {m["id"]: m["name"] for m in family_repo.list_members(conn)}
    lines = []
    for a in app_repo.list_apps(conn, status=None):
        state = "쓰는 중" if a["status"] == "active" else "끝남"
        owner = a.get("owner_id")
        if member is not None and owner is not None and owner != member:
            state = f"{names.get(owner, '가족')}님이 만들어 같이 쓰는 앱, {state}"
        lines.append(f"- {a['name']} ({state})")
    return "\n".join(lines) or "없음"


def pick(conn, provider: LLMProvider, today: date, name: str, kinds: list[str],
         found: list[dict]) -> tuple[list[dict], str | None]:
    """(the items the model picked, its first sentence). The interests it found are saved."""
    said_rows = said(conn, today)
    said_text = "\n".join(said_rows)
    muted = sorted(repo.muted_topics(conn, today) | repo.recent_topics(conn, today))
    prompt = render_prompt(
        "nudge", member=name, today=today.isoformat(), kinds=", ".join(prefs.kind_label(k) for k in kinds),
        profile_lines=profile_text.profile_lines(profile_repo.get_profile(conn)), apps=apps_text(conn),
        said="\n".join(f"- {s}" for s in said_rows) or "없음",
        interests="\n".join(f"- {i['topic']} ({i['strength']:.1f}): \"{i['quote']}\""
                            for i in repo.interests(conn)) or "없음",
        feedback=feedback_text(conn, today), muted=", ".join(muted) or "없음",
        candidates="\n".join(f"- c{n}: [{prefs.kind_label(c['kind'])}] {c['facts']}"
                             for n, c in enumerate(found, 1)) or "없음")
    data = provider.run("nudge", prompt, schema=load_schema("nudge"), tier="normal").data
    save_interests(conn, data.get("interests") or [], said_text)

    ideas = []
    if "app_idea" in kinds:
        skip = repo.muted_topics(conn, today) | repo.ever_topics(conn)
        for idea in (data.get("ideas") or [])[:MAX_IDEAS]:
            topic = "app:" + util.clip(str(idea.get("topic") or "").removeprefix("app:"), 20)
            quote = str(idea.get("quote") or "").strip()
            say = util.clip(idea.get("say"), 200)
            if topic == "app:" or topic in skip or not say or len(quote) < 4 or not quote_in_text(quote, said_text):
                ideas.append(None)
                continue
            ideas.append({"kind": "app_idea", "topic": topic, "say": say, "title": util.clip(idea.get("title"), 40),
                          "body": util.clip(idea.get("body"), 120), "score": float(idea.get("score") or 0)})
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
        picked.append({**base, "title": util.clip(p.get("title"), 40) or base["title"],
                       "body": util.clip(p.get("body"), 120) or base["body"], "why": util.clip(p.get("why"), 50),
                       "score": round((model + base["score"]) / 2, 3)})
    return picked, util.clip(data.get("intro"), 60) or None
