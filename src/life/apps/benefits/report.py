"""What 정부 혜택 tells the assistant (life.core.report): its headline number, the due dates, the
rows of today's briefing, what is waiting (questions, items not judged yet, benefits in use that end)
and its part of the morning push. Registered in routes.py as APP.report; the assistant's templates
draw it (life/assistant/briefing/templates/_report.html). docs/impl/30-apps-benefits.md

The rows are the entries of the tiers that are not folded (the same ones the app's own page opens
with); the briefing shows the first few and says how many more there are.
"""

from __future__ import annotations

from datetime import timedelta

from life.apps.benefits import views
from life.apps.benefits.app import APP
from life.apps.benefits.repo import member as benefit_repo
from life.core import config
from life.core.profile import view as profile_view
from life.apps.benefits.pushes import briefing_lines
from life.core.report import AppRef, Coming, Digest, Notice, Question, Report, Tile

VERDICT_BADGES = {"해당": ("해당", "ok"), "불확실": ("불확실", "warn"), "정보부족": ("정보 부족", "warn"),
                  "비해당": ("해당 안 됨", "gray")}
NO_BRIEFING = "아직 혜택 브리핑이 없어요. 평일 새벽 매일 실행이 끝나면 생겨요."
CONTEXT_ROWS = 20  # benefits of the briefing, and benefits in use, the chat is told of by number
CONTEXT_HEAD = ("지금 브리핑에 있는 혜택이다(먼저 챙길 것부터). 신청했다, 받는 중이다, 관심 없다, 나중에 보겠다는 말에는 "
                "benefit.state에 [혜택 N]의 N을 item_id로 쓴다. 혜택의 조건이나 내용을 물으면 ask를 쓴다.")
CONTEXT_USING = "쓰는 중이라고 표시한 혜택(내 혜택):"
NOTHING_TO_CHECK = "지금 확인할 혜택이 없어요."


def _badge(entry: dict) -> tuple[str, str]:
    """The one word at the end of a row: who in the family took it, else new or changed, else the verdict."""
    if entry.get("others"):
        return entry["others"][0]["label"], "ok"
    if entry.get("fresh"):
        return "새로", "blue"
    if entry.get("changed"):
        return "바뀜", "blue"
    verdict = entry.get("verdict")
    return VERDICT_BADGES.get(verdict, (verdict or "", "gray"))


def _row(entry: dict) -> Notice:
    headline, title = entry.get("headline"), entry.get("title")
    badge, tone = _badge(entry)
    kind = "new" if entry.get("fresh") else "changed" if entry.get("changed") else "benefit"
    return Notice(kind=kind, title=headline or title or "",
                  body=title if headline and title and headline != title else "",
                  url=f"/items/{entry['item_id']}" if entry.get("item_id") else APP.url,
                  due=entry.get("due"), badge=badge, tone=tone, key=f"i{entry.get('item_id')}")


def _coming(ctx, entries: list[dict], wallet: list[dict]) -> list[Coming]:
    """The deadlines within urgent_days and the benefits in use that end soon."""
    today = ctx.today.isoformat()
    until = (ctx.today + timedelta(days=config.settings().urgent_days)).isoformat()
    out: list[Coming] = []
    seen: set = set()
    for e in entries:
        due = e.get("due")
        if due and today <= due <= until and e.get("item_id") not in seen:
            seen.add(e.get("item_id"))
            out.append(Coming(key=f"i{e['item_id']}-due-{due}", date=due,
                              title=e.get("headline") or e.get("title") or "", url=f"/items/{e['item_id']}",
                              source=f"{APP.name} · 신청 기한", icon=APP.icon))
    for c in wallet:
        if c["ending"] and c["item"]["id"] not in seen and c["until"] >= today:
            out.append(Coming(key=f"i{c['item']['id']}-end-{c['until']}", date=c["until"], title=c["item"]["title"],
                              url=f"/items/{c['item']['id']}", source=f"{APP.name} · 쓰는 기간 끝남", icon=APP.icon))
    return out


def _context(entries: list[dict], wallet: list[dict]) -> str | None:
    """What the chat is told (Report.context): the rows of the briefing and the benefits in use, each
    with its item's number, so that a sentence can mark one (benefit.state). None with neither."""
    rows = [e for e in entries if e.get("item_id")]
    if not rows and not wallet:
        return None
    lines = [CONTEXT_HEAD]
    for e in rows[:CONTEXT_ROWS]:
        headline, title = e.get("headline"), e.get("title")
        name = f" ({title})" if headline and title and headline != title else ""
        due = f" | {e['due']}까지" if e.get("due") else ""
        lines.append(f"- [혜택 {e['item_id']}] {headline or title or ''}{name} | {e.get('verdict') or ''}{due}")
    if len(rows) > CONTEXT_ROWS:
        lines.append(f"- 그 밖에 {len(rows) - CONTEXT_ROWS}건 (정부 혜택 화면에 있다)")
    if not rows:
        lines.append("- (없음)")
    if wallet:
        lines.append(CONTEXT_USING)
        for c in wallet[:CONTEXT_ROWS]:
            until = f" | {c['until']}까지" if c.get("until") else ""
            lines.append(f"- [혜택 {c['item']['id']}] {c['item']['title']}{until}")
    return "\n".join(lines)


def _digest(ctx) -> Digest | None:
    """The benefits of today's briefing, while it has not been pushed (the daily run leaves that
    push to the morning one until remind_hour)."""
    briefing = benefit_repo.get_briefing(ctx.me, day=ctx.today.isoformat(), kind="daily")
    if briefing is None or briefing.get("pushed_at"):
        return None
    fresh = max(int(briefing.get("notify_count") or 0), 0)
    if not fresh:
        return None
    me, briefing_id = ctx.me, briefing["id"]
    return Digest(head=f"확인할 혜택 {fresh}건", lines=briefing_lines(briefing),
                  sent=lambda: benefit_repo.mark_briefing_pushed(me, briefing_id))


def build(ctx) -> Report:
    me, policy = ctx.me, ctx.policy
    digest = _digest(ctx)
    briefing, note = views.latest_briefing(me)
    view = views.briefing_view(policy, me, briefing) if briefing else None
    wallet = views.wallet_cards(policy, me)
    entries = [e for g in (view or {}).get("groups") or [] if not g.get("folded")
               for c in g["categories"] for e in c["entries"]]
    asked = benefit_repo.list_questions(me, status="open")
    questions = len(asked)
    notify = int((briefing or {}).get("notify_count") or 0)
    pending = views.pending_count(policy, me) if profile_view.share_of(me)["enough"] else 0
    flagged = sum(1 for c in wallet if c["flagged"])

    tiles = [Tile("확인할 혜택", notify, APP.url, "ok",
                  sub=f"질문 {questions}개 기다림" if questions else f"{APP.name} · {len(entries)}건")]
    if questions:
        tiles.append(Tile("질문", questions, "/questions", "blue"))

    notices: list[Notice] = []
    if pending:
        notices.append(Notice("pending", f"아직 판정하지 않은 항목이 {pending}건 있어요. 평일 새벽 매일 실행 때 판정해요.",
                              style="banner"))
    facts: list[Tile] = []
    if view is not None:
        s = view["summary"]
        facts = [Tile(label, s[key]) for key, label in (("urgent", "기한 가까움"), ("fresh", "새로"), ("changed", "바뀜"))
                 if s[key]]
        if view["open_questions"]:
            notices.append(Notice("questions", f"답을 기다리는 질문이 {view['open_questions']}건 있어요.",
                                  "답하면 더 정확하게 판정해요.", "/questions", style="callout"))
        notices += [_row(e) for e in entries]
    if flagged:
        notices.append(Notice("wallet", f"쓰고 있는 혜택 중 살펴볼 것 {flagged}건", url="/wallet", style="note"))

    return Report(app=AppRef.of(APP), tiles=tiles, coming=_coming(ctx, entries, wallet), notices=notices,
                  count=len(entries), note=(note or "") if view is not None else "", facts=facts,
                  empty=NO_BRIEFING if view is None else NOTHING_TO_CHECK, digest=digest,
                  badge=questions, badge_label=f"질문 {questions}개" if questions else "",
                  context=_context(entries, wallet),
                  questions=[Question(q["id"], q["text"], q["field_key"] or "", "benefit.answer") for q in asked])
