"""What the chat's prompt is made of, besides the profile and the active apps: what life still wants
to know, the apps that are over, what each app tells of itself, what is coming, the screens it can
open and the talk so far. docs/impl/41-assistant-chat.md

What comes from an app comes through the registry: its open questions and its own lines are in its
report (life.core.report), its screens are its registry.Page list. The chat names no app.
"""

from __future__ import annotations

import logging

from life.assistant.briefing import hub
from life.assistant.chat import attach
from life.assistant.chat import repo as chat_repo
from life.core import config, registry
from life.core.profile import fields
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo
from life.tools.appkit.describe import app_body, app_head, cut_app

log = logging.getLogger("life.pipeline")

PRIORITY_FIELDS = ("birth_year", "region_sido", "region_sigungu", "marital_status", "household_size",
                   "children_birth_years", "expecting_child", "employment_types", "housing_type",
                   "houses_owned", "income_band", "householder", "special_status", "disabled_self", "gender")
# The assistant's own screens the chat can open; the apps bring theirs (registry.pages()).
OWN_PAGES = [registry.Page("briefing", "/briefing", "브리핑", "모든 앱을 모아 보는 오늘 브리핑"),
             registry.Page("ask", "/ask", "물어보기", "정부 혜택 앱 · 원문에 물어보기"),
             registry.Page("profile", "/profile", "내 정보", "내 정보 (프로필)"),
             registry.Page("apps", "/apps", "홈", "앱 서랍"),
             registry.Page("settings", "/settings", "설정"),
             registry.Page("browse", "/browse", "브라우저 일", "비서에게 맡긴 브라우저 일과 그 결과")]
COMING_ROWS = 30  # rows of 다가오는 일 the prompt lists

assert all(k in fields.FIELD_BY_KEY and not fields.FIELD_BY_KEY[k].derived for k in PRIORITY_FIELDS)


def wanted(questions: list[dict], profile: dict) -> str:
    """What life still wants to know: the apps' open questions (waiting.py; oldest first), then the
    profile fields that matter most and are empty."""
    lines = []
    for q in reversed(questions):  # oldest first
        field = f" (필드 {q['field_key']})" if q["field_key"] else ""
        lines.append(f"- [질문 {q['id']}]{field} {q['text']}")
    for key in PRIORITY_FIELDS:
        if key not in profile:
            lines.append(f"- {key}: {fields.FIELD_BY_KEY[key].label}")
    return "\n".join(lines) if lines else "없음"


def past_apps_text(me_conn, apps: list[dict], talk: str) -> str:
    """Archived and deleted apps: each with the summary written when it was finished, and its
    records only when the talk names it (by its keywords or the telling words of its name), so a
    long list of old projects does not fill the prompt. The rest a lookup finds."""
    blocks = []
    for app in apps:
        if app.get("deleted_at"):
            when = f" (지운 앱, {app['deleted_at'][:10]}에 지움)"
        elif app.get("finished_at"):
            when = f" (마무리 {app['finished_at'][:10]})"
        else:
            when = " (보관함)"
        lines = [app_head(app) + when]
        summary = app.get("summary") or {}
        if summary.get("summary"):
            lines.append(f"  정리: {summary.get('title') or ''} {summary['summary']}".rstrip())
        for label, text in summary.get("facts") or []:
            lines.append(f"  · {label}: {text}")
        if project.mentions(app["spec"], talk):
            lines += app_body(app, app_repo.list_records(me_conn, app["id"]))
        else:
            lines.append("  (기록은 여기 안 보여요. 물으면 lookup으로 찾아요)")
        blocks.append(cut_app("\n".join(lines)))
    return "\n".join(blocks) if blocks else "없음"


def app_notes(reports: list) -> str:
    """What each app tells the chat of itself (Report.context: how to use what it holds for the member
    now, and the numbers its actions take), under the app's name. An app with nothing to tell, or
    whose report failed, is not there: the chat works without it."""
    blocks = [f"### {r.app.name}\n{r.context}" for r in reports if r.context]
    return "\n\n".join(blocks) if blocks else "없음"


def coming_text(ctx, reports: list) -> str:
    """다가오는 일 as the home and the briefing list it, a line each with the key and the date the
    action coming.seen takes; a row the member hid is marked."""
    rows = hub.coming_rows(ctx.me, reports, ctx.today, hidden=False)
    hid = hub.seen_rows(ctx.me, ctx.today)
    lines = []
    for r in rows[:COMING_ROWS]:
        when = "오늘" if r["days"] == 0 else f"D-{r['days']}" if r["days"] > 0 else f"{-r['days']}일 지남"
        mark = " (숨김)" if r["key"] in hid else ""
        lines.append(f"- [{r['key']} | {r['date']}] {when} {r['title']} · {r['source']}{mark}")
    if len(rows) > COMING_ROWS:
        lines.append(f"- 그 밖에 {len(rows) - COMING_ROWS}건")
    return "\n".join(lines) if lines else "없음"


def targets() -> dict[str, tuple[str, str]]:
    """{name: (url, label)} of the screens the chat can open: the assistant's own, then the apps'."""
    return {p.key: (p.url, p.label) for p in [*OWN_PAGES, *registry.pages()]}


def targets_text() -> str:
    return "\n".join(f"- {p.key}: {p.hint or p.label}" for p in [*OWN_PAGES, *registry.pages()])


def history(turns: list[dict]) -> str:
    lines = []
    for turn in turns:
        lines.append(f"사용자: {turn['message']}{attach.history_note(turn.get('attachments'))}")
        reply = (turn.get("reply") or {}).get("reply")
        if reply:
            lines.append(f"봇: {reply}")
    return "\n".join(lines) if lines else "없음"


def earlier_turns(me_conn, turn_id: int) -> list[dict]:
    """The member's last finished turns before this one (config chat_context_turns), oldest first."""
    n = max(0, config.settings().chat_context_turns)
    if n == 0:
        return []
    done = [t for t in chat_repo.list_chat_turns(me_conn, limit=n + 20)
            if t["id"] < turn_id and t["status"] == "done"]
    return list(reversed(done[:n]))  # oldest first
