"""What the chat's prompt is made of, besides the profile and the active apps: what life still wants
to know, the apps that are over, the member's ticker trends, the screens it can open and the talk
so far. docs/impl/41-assistant-chat.md
"""

from __future__ import annotations

import logging

from life.assistant.chat import attach, judging
from life.assistant.chat import repo as chat_repo
from life.core import config
from life.core.db import conn as db_conn
from life.core.profile import fields
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo
from life.tools.appkit.describe import app_body, app_head, cut_app

log = logging.getLogger("life.pipeline")

PRIORITY_FIELDS = ("birth_year", "region_sido", "region_sigungu", "marital_status", "household_size",
                   "children_birth_years", "expecting_child", "employment_types", "housing_type",
                   "houses_owned", "income_band", "householder", "special_status", "disabled_self", "gender")
TARGETS = {"briefing": ("/briefing", "브리핑"), "benefits": ("/benefits", "정부 혜택"),
           "wallet": ("/wallet", "내 혜택"), "questions": ("/questions", "질문"), "ask": ("/ask", "물어보기"),
           "filtered": ("/filtered", "걸러낸 것"), "profile": ("/profile", "내 정보"), "apps": ("/apps", "홈"),
           "settings": ("/settings", "설정"), "stocks": ("/stocks", "주식칼럼"),
           "stocks_ticker": ("/stocks/ticker", "티커 동향")}
TARGET_HINTS = {"briefing": "모든 앱을 모아 보는 오늘 브리핑", "benefits": "정부 혜택 앱 (혜택 목록)",
                "wallet": "정부 혜택 앱 · 쓰는 중인 혜택", "questions": "정부 혜택 앱 · 답을 기다리는 질문",
                "ask": "정부 혜택 앱 · 원문에 물어보기", "filtered": "정부 혜택 앱 · 걸러낸 것",
                "profile": "내 정보 (프로필)", "apps": "앱 서랍", "settings": "설정",
                "stocks": "주식칼럼 앱 · 메르 컬럼과 GANT 해석 (찾기·태그)",
                "stocks_ticker": "주식칼럼 앱 · 티커를 넣으면 SNS·뉴스·컬럼을 모아 동향을 정리"}

assert all(k in fields.FIELD_BY_KEY and not fields.FIELD_BY_KEY[k].derived for k in PRIORITY_FIELDS)


def wanted(me_conn, profile: dict) -> str:
    """What life still wants to know: the open questions (oldest first), then the profile fields
    that matter most and are empty."""
    lines = []
    for q in reversed(judging.open_questions(me_conn)):  # oldest first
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


def stocks_text(me_conn) -> str:
    """The member's last ticker trends (주식칼럼). stock_trends is in me.db, which a member's
    connection has attached: the unqualified name finds it there. ("assistant.chat -> apps.stocks"
    in KNOWN, tests/test_layers.py: the one place the chat reads the stocks app.)"""
    from life.apps.stocks import trend

    try:
        return trend.chat_text(me_conn, getattr(me_conn, "member_id", None) or db_conn.OWNER_ID)
    except Exception as exc:  # noqa: BLE001 - the chat works without it
        log.info("chat: stock trends left out: %s", exc)
        return "(없음)"


def targets_text() -> str:
    return "\n".join(f"- {name}: {TARGET_HINTS.get(name, label)}" for name, (_, label) in TARGETS.items())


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
