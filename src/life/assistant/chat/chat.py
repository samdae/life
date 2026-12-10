"""The home chat. See docs/IMPLEMENTATION.md section 8.14.

One message, one model call (mid). The answer carries everything the message asked for at once:
a reply, profile values and answers to open questions (each with the owner's own words as its
quote), a question for the ask worker, a screen to open, records for the owner's apps, and a
request to make or change an app. An app request goes to the build calls (smart): a plan (the
spec, starter records and a brief for the screen, or first a few questions with real choices),
then the screen itself (life.tools.appkit.screen), checked and written again once if it breaks a rule.

Records can be added, changed or removed by words ("드레스 투어 끝났어"), and a project can be
finished: a summary call (mid) writes up its records around the numbers code works out, and
applying it archives the app with that summary. Archived and deleted apps are in the prompt too,
so the owner can still ask about them; their records come in only when the talk names them.
A question the prompt's records cannot answer (older records, totals over a period, a past app)
asks for a lookup (life.assistant.chat.lookup): every record of every app the member sees, searched
in code and read by the model, wider and wider before it asks the member where it was.

Nothing changes on its own: values, answers, records, apps and finishing are proposals the
owner ticks and applies (an app after a live preview). A quote that is not in what the owner
wrote drops its proposal, so the model cannot make values up.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any

from life.core import config
from life.tools.appkit import project
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec
from life.tools.appkit import store as app_store
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.core.db import util as db_util
from life.assistant.chat import repo as chat_repo
from life.apps.benefits.repo import member as benefit_repo
from life.tools.appkit import repo as app_repo
from life.core.profile import repo as profile_repo
from life.core.llm import cancel
from life.core.llm.provider import LLMCancelled, LLMProvider, get_provider, load_schema, render_prompt
from life.assistant.chat import attach, lookup
from life.core.evidence import quote_in_text
from life.core.profile import fields

log = logging.getLogger("life.pipeline")

MAX_MESSAGE_CHARS = 2000
MAX_ANSWER_CHARS = 2000
MAX_RECORDS = 30  # a pasted schedule or estimate can hold many
RECORD_ACTIONS = ("add", "change", "remove")
FINISH_RECORD_CHARS = 40_000
SUMMARY_HIGHLIGHTS = 6
RECORDS_IN_PROMPT = 30  # newest records of each collection the chat sees
APP_TEXT_CHARS = 12000  # per app, so one big app cannot crowd out the rest of the prompt
MAX_QUESTIONS = 4
MAX_ROUNDS = 3  # rounds of questions before a new app's 기획서 (docs/APP_CONTAINER.md 5.2)
SKIP_QUESTIONS = "이대로 만들어 줘"
PLAN_CONFIRM = "기획서대로 만들어 줘"
CODE_TRIES = 3  # write the app's code, test-run it, hand the failures back
TEST_LOG_LINES = 15
SEED_IN_SCREEN_PROMPT = 8
SCREEN_IN_PROMPT_CHARS = 150_000
PROGRESS_PLAN = "앱을 설계하는 중이에요."
PROGRESS_SCREEN = "앱 화면을 짜는 중이에요. 2~5분 걸릴 수 있어요."
PROGRESS_FIX = "화면에서 고칠 곳이 있어 다시 짜는 중이에요."
PROGRESS_FINISH = "프로젝트를 정리하는 중이에요."
PROGRESS_CODE = "앱 서버 코드를 짜고 시험으로 돌려 보는 중이에요. 몇 분 걸릴 수 있어요."
PROGRESS_CODE_FIX = "시험 실행에서 고칠 곳이 있어 코드를 다시 짜는 중이에요."
# The build progress bar: (progress text, step, start %, end %, seconds to go ~63% of the way). A
# stage creeps toward its end and never reaches it; the fix starts near where a screen usually is.
BUILD_STEPS = ("설계", "코드·시험", "화면 짜기")
BUILD_STAGES = ((PROGRESS_PLAN, 0, 3, 20, 50), (PROGRESS_CODE, 1, 20, 45, 120), (PROGRESS_CODE_FIX, 1, 35, 50, 120),
                (PROGRESS_SCREEN, 2, 50, 90, 150), (PROGRESS_FIX, 2, 80, 97, 120))
CHAT_WORKERS = 2  # a turn sent with 지금 보내기 is answered while an earlier one (an app build) runs
LOOKUP_FAILED = "기록을 찾다가 문제가 생겼어요. 잠시 뒤에 다시 물어봐 주세요."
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
_NOTE_KEYS = {"dependents_note", "planned_events_note", "focus_note", "other_income_note"}

assert all(k in fields.FIELD_BY_KEY and not fields.FIELD_BY_KEY[k].derived for k in PRIORITY_FIELDS)


def submit_message(message: str, member_id: int = db_conn.OWNER_ID,
                   attachments: list[dict] | None = None, *, skip_wait: bool = False) -> int:
    conn = db_conn.connect_member(member_id)
    try:
        return chat_repo.create_chat_turn(conn, message, attachments, skip_wait=skip_wait)
    finally:
        conn.close()


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def elapsed_text(seconds: int) -> str:
    minutes, sec = divmod(max(0, int(seconds)), 60)
    return f"{minutes}분 {sec}초째" if minutes else f"{sec}초째"


def build_stage(turn: dict, now: datetime | None = None) -> dict | None:
    """Where an app build of a waiting turn is, for its progress bar: {step, steps, percent,
    elapsed}. None when the turn is not building an app (yet)."""
    if turn.get("status") not in ("queued", "running"):
        return None
    stage = next((st for st in BUILD_STAGES if st[0] == turn.get("progress")), None)
    if stage is None:
        return None
    _text, step, low, high, pace = stage
    now = now or datetime.now(timezone.utc)
    since = _parse_time(turn.get("progress_at")) or now
    began = _parse_time(turn.get("created_at")) or since
    gone = max(0.0, (now - since).total_seconds())
    percent = low + (high - low) * (1 - math.exp(-gone / pace))
    elapsed = int(max(0.0, (now - began).total_seconds()))
    return {"step": step, "steps": list(BUILD_STEPS), "percent": round(percent, 1), "elapsed": elapsed,
            "elapsed_text": elapsed_text(elapsed)}


def family_text(me_conn) -> str:
    """Who is in the family and who is talking, for the build prompt's shared choice."""
    members = family_repo.list_members(me_conn)
    me = db_util.member_of(me_conn)
    if len(members) <= 1:
        return "가족 1명. 혼자 쓰는 life다."
    names = ", ".join(m["name"] for m in members)
    talking = next((m["name"] for m in members if m["id"] == me), "")
    return f"가족 {len(members)}명: {names}. 지금 요청한 사람: {talking}."


# --- prompt material ---------------------------------------------------------------------------


def display_value(field: fields.Field, value: Any) -> str:
    """A profile value as the owner reads it."""
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "없음"
    if field.type == "money" and isinstance(value, int):
        return f"{value:,}원"
    return f"{value}{field.unit}" if field.unit and isinstance(value, int) else str(value)


def dictionary_text() -> str:
    lines = []
    for f in fields.INPUT_FIELDS:
        parts = [f"- {f.key} ({f.type}): {f.label}"]
        if f.options:
            parts.append("선택지: " + ", ".join(f.options))
        if f.unit:
            parts.append("단위: " + f.unit)
        if f.help:
            parts.append(f.help)
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _profile_lines(profile: dict) -> str:
    lines = []
    for f in fields.INPUT_FIELDS:
        if f.key in profile:
            value = profile[f.key]
            text = json.dumps(value, ensure_ascii=False) if f.key in _NOTE_KEYS else display_value(f, value)
            lines.append(f"- {f.key}: {text}")
    return "\n".join(lines) if lines else "없음"


def _wanted(me_conn, profile: dict) -> str:
    lines = []
    for q in reversed(benefit_repo.list_questions(me_conn, status="open")):  # oldest first
        field = f" (필드 {q['field_key']})" if q["field_key"] else ""
        lines.append(f"- [질문 {q['id']}]{field} {q['text']}")
    for key in PRIORITY_FIELDS:
        if key not in profile:
            lines.append(f"- {key}: {fields.FIELD_BY_KEY[key].label}")
    return "\n".join(lines) if lines else "없음"


def _app_head(app: dict) -> str:
    s = app["spec"]
    head = f"- [앱 {app['id']}] {s.get('icon') or ''} {s['name']}"
    return head + (f": {s['description']}" if s.get("description") else "")


def _app_body(app: dict, rows: list[dict]) -> list[str]:
    """Collections, fields and the newest records of each collection."""
    lines = []
    for c in app["spec"]["collections"]:
        kind = "한 건" if c["single"] else "여러 건"
        lines.append(f"  - 묶음 {c['key']} ({kind}): {c['label']}")
        for f in c["fields"]:
            opts = f": {'/'.join(f['options'])}" if f["options"] else ""
            need = ", 필수" if f["required"] else ""
            lines.append(f"    - {f['key']} ({f['type']}{opts}{need}): {f['label']}")
        mine = [r for r in rows if (r.get("collection") or app_spec.MAIN) == c["key"]]
        lines += [f"    {line}" for line in lookup.summary_lines(c, mine)]
        if mine:
            lines.append(f"    기록 {len(mine)}건" + (f" 중 최근 {RECORDS_IN_PROMPT}건" if len(mine) > RECORDS_IN_PROMPT else "")
                         + ":")
            for r in mine[:RECORDS_IN_PROMPT]:
                lines.append(f"    · #{r['id']} {json.dumps(r.get('values') or {}, ensure_ascii=False)}")
    return lines


def _cut_app(text: str) -> str:
    if len(text) > APP_TEXT_CHARS:
        text = text[:APP_TEXT_CHARS] + "\n    (기록이 많아 뒤는 줄였어요)"
    return text


def apps_text(apps: list[dict], records: dict[int, list[dict]] | None = None) -> str:
    """The owner's apps for the chat prompt: collections, fields and the newest records."""
    blocks = [_cut_app("\n".join([_app_head(app)] + _app_body(app, (records or {}).get(app["id"]) or [])))
              for app in apps]
    return "\n".join(blocks) if blocks else "없음"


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
        lines = [_app_head(app) + when]
        summary = app.get("summary") or {}
        if summary.get("summary"):
            lines.append(f"  정리: {summary.get('title') or ''} {summary['summary']}".rstrip())
        for label, text in summary.get("facts") or []:
            lines.append(f"  · {label}: {text}")
        if project.mentions(app["spec"], talk):
            lines += _app_body(app, app_repo.list_records(me_conn, app["id"]))
        else:
            lines.append("  (기록은 여기 안 보여요. 물으면 lookup으로 찾아요)")
        blocks.append(_cut_app("\n".join(lines)))
    return "\n".join(blocks) if blocks else "없음"


def _stocks_text(me_conn) -> str:
    """The member's last ticker trends (주식칼럼). stock_trends is in me.db, which a member's
    connection has attached: the unqualified name finds it there."""
    from life.apps.stocks import trend

    try:
        return trend.chat_text(me_conn, getattr(me_conn, "member_id", None) or db_conn.OWNER_ID)
    except Exception as exc:  # noqa: BLE001 - the chat works without it
        log.info("chat: stock trends left out: %s", exc)
        return "(없음)"


def _targets_text() -> str:
    return "\n".join(f"- {name}: {TARGET_HINTS.get(name, label)}" for name, (_, label) in TARGETS.items())


def _money_fields_text() -> str:
    return "\n".join(f"- {f.key}: {f.label}" for f in fields.INPUT_FIELDS if f.type == "money")


def _history(turns: list[dict]) -> str:
    lines = []
    for turn in turns:
        lines.append(f"사용자: {turn['message']}{attach.history_note(turn.get('attachments'))}")
        reply = (turn.get("reply") or {}).get("reply")
        if reply:
            lines.append(f"봇: {reply}")
    return "\n".join(lines) if lines else "없음"


def _earlier_turns(me_conn, turn_id: int) -> list[dict]:
    n = max(0, config.settings().chat_context_turns)
    if n == 0:
        return []
    done = [t for t in chat_repo.list_chat_turns(me_conn, limit=n + 20)
            if t["id"] < turn_id and t["status"] == "done"]
    return list(reversed(done[:n]))  # oldest first


# --- cleaning the answer ---------------------------------------------------------------------------


def _parse_json(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _quote_source(quote: str, said: str, photos: bool) -> str | None:
    """'words' when the quote is in what the member wrote or in the documents they sent;
    'photo' when it is not but the message came with photos (then it is what the model read in
    them, which code cannot check: the card marks it so the member looks); else None (dropped)."""
    if quote_in_text(quote, said):
        return "words"
    if photos and len(quote.strip()) >= 2:
        return "photo"
    return None


def _clean_values(data: dict, profile: dict, said: str, photos: bool = False) -> list[dict]:
    kept: dict[str, dict] = {}
    for v in data.get("values") or []:
        f = fields.FIELD_BY_KEY.get(v.get("field") or "")
        if f is None or f.derived:
            continue
        try:
            value = fields.validate_value(f.key, _parse_json(v.get("value_json")))
        except (ValueError, KeyError):
            log.info("chat: dropped a %s value that does not fit the field", f.key)
            continue
        if value is None or profile.get(f.key) == value:
            continue
        quote = (v.get("quote") or "").strip()
        source = _quote_source(quote, said, photos)
        if source is None:
            log.info("chat: dropped a %s value whose quote is not in the owner's words", f.key)
            continue
        current = profile.get(f.key)
        kept[f.key] = {"field": f.key, "label": f.label, "value": value, "display": display_value(f, value),
                       "current": None if current is None else display_value(f, current), "quote": quote}
        if source == "photo":
            kept[f.key]["from_photo"] = True
    return list(kept.values())


def _clean_answers(data: dict, me_conn, said: str, photos: bool = False) -> list[dict]:
    open_free = {q["id"]: q for q in benefit_repo.list_questions(me_conn, status="open") if not q["field_key"]}
    out: dict[int, dict] = {}
    for a in data.get("answers") or []:
        q = open_free.get(a.get("question_id"))
        answer = (a.get("answer") or "").strip()
        quote = (a.get("quote") or "").strip()
        source = _quote_source(quote, said, photos)
        if q is None or not answer or len(answer) > MAX_ANSWER_CHARS or source is None:
            continue
        out[q["id"]] = {"question_id": q["id"], "question": q["text"], "answer": answer, "quote": quote}
        if source == "photo":
            out[q["id"]]["from_photo"] = True
    return list(out.values())


def _clean_open(target: Any, apps: dict[int, dict]) -> dict | None:
    if not isinstance(target, str):
        return None
    if target in TARGETS:
        url, label = TARGETS[target]
        return {"url": url, "label": label}
    if target.startswith("app:"):
        try:
            app = apps.get(int(target[4:]))
        except ValueError:
            return None
        if app is not None:
            return {"url": f"/apps/{app['id']}", "label": app["spec"]["name"]}
    return None


def _record_add(app: dict, r: dict) -> dict:
    coll = app_spec.collection(app["spec"], r.get("collection") or app_spec.MAIN)
    values = app_spec.clean_record(app["spec"], coll["key"], _parse_json(r.get("values_json")),
                                   partial=coll["single"])
    return {"action": "add", "collection": coll["key"], "collection_label": coll["label"], "values": values,
            "display": [[f["label"], app_spec.display(f, values[f["key"]])]
                        for f in coll["fields"] if f["key"] in values]}


def _record_change(app: dict, rec: dict, r: dict) -> dict:
    """A change to a record: the given fields (null empties one), checked as the whole record it
    makes. display: [label, before, after] of each field that changes."""
    coll = app_spec.collection(app["spec"], rec.get("collection") or app_spec.MAIN)
    changes = _parse_json(r.get("values_json"))
    if not isinstance(changes, dict):
        raise app_spec.SpecError("바꿀 내용이 올바르지 않아요.")
    own = {f["key"] for f in coll["fields"]}
    emptied = sorted(k for k, v in changes.items() if v is None and k in own)
    given = {k: v for k, v in changes.items() if v is not None}
    clean = app_spec.clean_record(app["spec"], coll["key"], given, partial=True) if given else {}
    before = {k: v for k, v in (rec.get("values") or {}).items() if k in own}
    after = {k: v for k, v in {**before, **clean}.items() if k not in emptied}
    app_spec.clean_record(app["spec"], coll["key"], after)  # still a whole record (required fields)
    display = [[f["label"], app_spec.display(f, before.get(f["key"])) or "(없음)",
                app_spec.display(f, after.get(f["key"])) or "(비움)"]
               for f in coll["fields"] if before.get(f["key"]) != after.get(f["key"])]
    if not display:
        raise app_spec.SpecError("바뀌는 것이 없어요.")
    return {"action": "change", "collection": coll["key"], "collection_label": coll["label"],
            "record_id": rec["id"], "title": project.title_of(coll, before),
            "values": {**clean, **{k: None for k in emptied}}, "display": display}


def _record_remove(app: dict, rec: dict) -> dict:
    coll = app_spec.collection(app["spec"], rec.get("collection") or app_spec.MAIN)
    values = rec.get("values") or {}
    shown = [[f["label"], app_spec.display(f, values[f["key"]])]
             for f in coll["fields"] if values.get(f["key"]) is not None][:4]
    return {"action": "remove", "collection": coll["key"], "collection_label": coll["label"],
            "record_id": rec["id"], "title": project.title_of(coll, values), "values": {}, "display": shown}


def _clean_records(data: dict, apps: dict[int, dict], said: str, me_conn, photos: bool = False) -> list[dict]:
    """New records, changes and removals for the owner's active apps. A change or removal names
    a record of that app by id; a change must leave a whole record behind."""
    out = []
    for r in data.get("records") or []:
        app = apps.get(r.get("app_id"))
        quote = (r.get("quote") or "").strip()
        action = r.get("action") or "add"
        source = _quote_source(quote, said, photos)
        if app is None or action not in RECORD_ACTIONS or source is None:
            continue
        try:
            if action == "add":
                item = _record_add(app, r)
            else:
                rid = r.get("record_id")
                rec = app_repo.get_record(me_conn, rid) if isinstance(rid, int) and not isinstance(rid, bool) else None
                if rec is None or rec["app_id"] != app["id"]:
                    log.info("chat: dropped a %s of a record that app %s does not have", action, app["id"])
                    continue
                item = _record_change(app, rec, r) if action == "change" else _record_remove(app, rec)
        except app_spec.SpecError as exc:
            log.info("chat: dropped a record %s for app %s: %s", action, app["id"], exc)
            continue
        out.append({"app_id": app["id"], "app_name": app["spec"]["name"], **item, "quote": quote,
                    **({"from_photo": True} if source == "photo" else {})})
        if len(out) >= MAX_RECORDS:
            break
    return out


def _records_for_finish(app: dict, records: list[dict]) -> str:
    colls = {c["key"]: c for c in app["spec"]["collections"]}
    lines = []
    for r in reversed(records):  # oldest first
        coll = colls.get(r.get("collection") or app_spec.MAIN)
        label = coll["label"] if coll else (r.get("collection") or "")
        lines.append(f"- [{label}] {json.dumps(r.get('values') or {}, ensure_ascii=False)}")
    text = "\n".join(lines)
    if len(text) > FINISH_RECORD_CHARS:
        text = text[:FINISH_RECORD_CHARS] + "\n(기록이 많아 뒤는 줄였어요)"
    return text or "없음"


def _finish(me_conn, turn_id: int, app: dict, message: str, profile: dict, provider: LLMProvider) -> dict:
    """The summary of a project the owner is finishing: numbers worked out by code, words by the
    model, and the profile values the end of it changes (e.g. a wedding done: married), each
    quoting the records or the owner's words. Nothing is stored until the owner applies it."""
    chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_FINISH)
    today = config.today_local()
    records = app_repo.list_records(me_conn, app["id"])
    facts = project.facts(app, records, today)
    spec = app["spec"]
    records_text = _records_for_finish(app, records)
    prompt = render_prompt(
        "finish", today=today.isoformat(), dictionary=dictionary_text(), profile_lines=_profile_lines(profile),
        app="\n".join([_app_head(app)] + _app_body(app, [])),
        facts="\n".join(f"- {label}: {text}" for label, text in facts),
        records=records_text, message=message)
    data = provider.run("finish", prompt, schema=load_schema("finish"), tier="mid").data
    values = [{**v, "source": "finish"} for v in _clean_values(data, profile, f"{message}\n{records_text}")]

    def line(value: Any, limit: int) -> str:
        s = value.strip() if isinstance(value, str) else ""
        return s if len(s) <= limit else s[:limit - 1] + "…"

    highlights = [line(h, 80) for h in data.get("highlights") or [] if line(h, 80)][:SUMMARY_HIGHLIGHTS]
    return {"app_id": app["id"], "app_name": spec["name"], "icon": spec.get("icon") or "",
            "color": spec.get("color") or "green", "title": line(data.get("title"), 40) or spec["name"],
            "summary": line(data.get("summary"), 600), "highlights": highlights, "facts": facts,
            "written_on": today.isoformat(), "values": values}


def _clean_questions(raw: Any) -> list[dict]:
    out: list[dict] = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict):
            continue
        text = (q.get("text") or "").strip() if isinstance(q.get("text"), str) else ""
        kind = q.get("kind")
        if not text or len(text) > 100 or kind not in ("multi", "single", "text"):
            continue
        options: list[str] = []
        if kind != "text":
            for o in q.get("options") or []:
                o = o.strip() if isinstance(o, str) else ""
                if o and len(o) <= 40 and o not in options:
                    options.append(o)
            if len(options) < 2:
                continue
        out.append({"text": text, "kind": kind, "options": options[:8]})
        if len(out) >= MAX_QUESTIONS:
            break
    return out


def _dropped(old: dict, new: dict) -> list[str]:
    """Labels of collections and fields of the old spec that the new one no longer has."""
    out = []
    new_colls = {c["key"]: c for c in new["collections"]}
    for c in old["collections"]:
        nc = new_colls.get(c["key"])
        if nc is None:
            out.append(c["label"])
            continue
        keys = {f["key"] for f in nc["fields"]}
        out.extend(f"{c['label']}의 {f['label']}" for f in c["fields"] if f["key"] not in keys)
    return out


def _data_sample(seed: list[dict], records: list[dict]) -> str:
    lines = [f"- {r.get('collection') or app_spec.MAIN}: {json.dumps(r.get('values') or {}, ensure_ascii=False)}"
             for r in records[:SEED_IN_SCREEN_PROMPT]]
    lines += [f"- {s['collection']}: {json.dumps(s['values'], ensure_ascii=False)}"
              for s in seed[:SEED_IN_SCREEN_PROMPT]]
    return "\n".join(lines) if lines else "없음"


def _write_screen(request: str, spec: dict, brief: str, sample: str, app: dict | None, history: str,
                  problem: str, provider: LLMProvider) -> Any:
    current = (app or {}).get("screen_html") or "없음"
    prompt = render_prompt(
        "build_screen", today=config.today_local().isoformat(), request=request, history=history,
        spec=json.dumps(spec, ensure_ascii=False, indent=1), brief=brief or "없음", seed_sample=sample,
        current_screen=current[:SCREEN_IN_PROMPT_CHARS], problem=problem)
    return provider.run("build_screen", prompt, schema=load_schema("build_screen"), tier="smart").data.get("html")


def _toolkit_text() -> str:
    from pathlib import Path

    return (Path(__file__).resolve().parents[2] / "tools" / "toolkit" / "toolkit.md").read_text(encoding="utf-8")


def _test_summary(key: str, kind: str, label: str, result: dict) -> dict:
    records = result.get("records") or {}
    return {"key": key, "kind": kind, "label": label, "ok": bool(result.get("ok")), "error": result.get("error"),
            "seconds": result.get("seconds"),
            "notifications": [n.get("title") for n in result.get("notifications") or []][:5],
            "records": {k: len(v) for k, v in records.items()},
            "result": json.dumps(result.get("result"), ensure_ascii=False, default=str)[:300]
            if result.get("result") is not None else None,
            "logs": (result.get("logs") or [])[-TEST_LOG_LINES:]}


def _problem_text(tests: list[dict], results: list[dict]) -> str:
    lines = []
    for t, r in zip(tests, results):
        if t["ok"]:
            continue
        lines.append(f"## {t['kind']} {t['key']} 실패: {t['error']}")
        if r.get("traceback"):
            lines.append(r["traceback"][-1500:])
        lines += t["logs"]
    return "\n".join(lines)


def _write_code(me_conn, turn_id: int, request: str, spec: dict, code_brief: str, seed: list[dict],
                app: dict | None, history: str, provider: LLMProvider) -> dict:
    """The app's code: written (build_code), test-run (every job and action, records in memory from
    the seed, no pushes) and handed back with the failures, up to CODE_TRIES times."""
    from life.tools.appkit import code as app_code
    from life.tools.appkit import runner

    current = app_code.read_code(app["id"]) if app else None
    member = db_util.member_of(me_conn) or db_conn.OWNER_ID
    problem, code, tests = "없음", None, []
    for attempt in range(1, CODE_TRIES + 1):
        prompt = render_prompt(
            "build_code", today=config.today_local().isoformat(), request=request, history=history,
            spec=json.dumps(spec, ensure_ascii=False, indent=1), code_brief=code_brief or "없음",
            seed_sample=_data_sample(seed, []), toolkit=_toolkit_text(),
            current_code=(code or current or "없음")[:60_000], problem=problem)
        code = (provider.run("build_code", prompt, schema=load_schema("build_code"), tier="mid").data.get("code") or "")
        cancel.check()
        try:
            compile(code, "app.py", "exec")
        except SyntaxError as exc:
            problem = f"파이썬 문법 오류: {exc}"
            tests = [{"key": "app.py", "kind": "코드", "label": "코드", "ok": False, "error": problem,
                      "notifications": [], "records": {}, "result": None, "logs": [], "seconds": 0}]
            chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_CODE_FIX)
            continue
        target = {"name": spec["name"], "spec": spec}
        tests, results = [], []
        for job in spec.get("jobs") or []:
            r = runner.run(target, job["key"], member_id=member, test=True, code=code, seed=seed)
            results.append(r)
            tests.append(_test_summary(job["key"], "자동 작업", job["label"], r))
        for action in spec.get("actions") or []:
            r = runner.run(target, action["key"], member_id=member, args={}, test=True, code=code, seed=seed)
            results.append(r)
            tests.append(_test_summary(action["key"], "기능", action["label"], r))
        cancel.check()
        if all(t["ok"] for t in tests):
            return {"code": code, "tests": tests, "error": None, "tries": attempt}
        problem = _problem_text(tests, results)
        log.info("chat: code attempt %d failed: %s", attempt, problem[:300])
        chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_CODE_FIX)
    failed = [t for t in tests if not t["ok"]]
    return {"code": code, "tests": tests, "tries": CODE_TRIES,
            "error": "시험 실행에서 다 되지 않았어요: " + ", ".join(f"{t['label']} ({t['error']})" for t in failed)[:400]}


def _make(me_conn, turn_id: int, request: str, spec: dict, seed: list[dict], brief: str, code_brief: str,
          app: dict | None, history: str, shared: bool, provider: LLMProvider) -> dict:
    """The app itself from a settled design: its code (written and test-run) and its screen."""
    code = None
    if app_spec.has_code(spec):
        chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_CODE)
        try:
            code = _write_code(me_conn, turn_id, request, spec, code_brief, seed, app, history, provider)
        except LLMCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the screen and the records still stand
            log.warning("chat: code call failed: %s", exc)
            code = {"code": None, "tests": [], "error": "앱 코드를 받지 못했어요.", "tries": 0}
    records = app_repo.list_records(me_conn, app["id"]) if app else []
    sample = _data_sample(seed, records)
    if code and code.get("tests"):
        brief = (brief + "\n\n시험 실행에서 앱 코드가 돌려준 값(화면이 life.call로 받는 모양):\n"
                 + "\n".join(f"- {t['key']}: {t['result']}" for t in code["tests"] if t.get("result"))).strip()

    chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_SCREEN)
    screen = screen_error = None
    problem = "없음"
    try:
        for attempt in (1, 2):
            html = _write_screen(request, spec, brief, sample, app, history, problem, provider)
            try:
                screen = app_screen.check_screen(html)
                break
            except app_spec.SpecError as exc:
                log.info("chat: screen attempt %d broke a rule: %s", attempt, exc)
                problem = screen_error = str(exc)
                chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_FIX)
        if screen is not None:
            screen_error = None
    except LLMCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - the spec still stands; the basic screen shows it
        log.warning("chat: screen call failed: %s", exc)
        screen, screen_error = None, "화면 코드를 받지 못했어요."
    return {"app_id": app["id"] if app else None, "spec": spec, "summary": app_spec.describe(spec),
            "seed": seed, "screen": screen, "screen_error": screen_error,
            "dropped": _dropped(app["spec"], spec) if app else [],
            "code": (code or {}).get("code"), "code_tests": (code or {}).get("tests") or [],
            "code_error": (code or {}).get("error"), "code_brief": code_brief,
            "shared": shared if app is None else app["shared"]}


def _build(me_conn, turn_id: int, request: str, app: dict | None, history: str, may_ask: bool,
           provider: LLMProvider, *, round_no: int = 1) -> dict:
    """The build calls for one app request: {build, plan, questions, error, reply}. A new app stops
    at its 기획서 (plan); the member's 만들기 makes it (build_from_plan)."""
    chat_repo.set_chat_progress(me_conn, turn_id, PROGRESS_PLAN)
    prompt = render_prompt(
        "build", today=config.today_local().isoformat(), request=request,
        current_spec=json.dumps(app["spec"], ensure_ascii=False) if app else "없음",
        money_fields=_money_fields_text(), history=history, may_ask="예" if may_ask else "아니오",
        round=str(round_no), max_rounds=str(MAX_ROUNDS), family=family_text(me_conn),
        toolkit_short=_toolkit_text().split("## 도구", 1)[0][:3000])
    data = provider.run("build", prompt, schema=load_schema("build"), tier="smart").data
    reply = (data.get("reply") or "").strip()
    out: dict[str, Any] = {"build": None, "plan": None, "questions": None, "error": None, "reply": reply}
    questions = _clean_questions(data.get("questions")) if may_ask else []
    if questions:
        out["questions"] = {"request": request, "questions": questions, "round": round_no, "rounds": MAX_ROUNDS}
        return out
    try:
        spec = app_spec.validate_spec(data.get("spec"))
    except app_spec.SpecError as exc:
        out["error"] = str(exc)
        return out
    seed = app_spec.clean_seed(spec, data.get("seed"))
    brief = (data.get("screen_brief") or "").strip()
    code_brief = (data.get("code_brief") or "").strip() if isinstance(data.get("code_brief"), str) else ""
    shared = (data.get("shared") is True and len(family_repo.list_members(me_conn)) > 1) if app is None else app["shared"]
    if app is None:
        features = [f.strip()[:80] for f in data.get("features") or [] if isinstance(f, str) and f.strip()][:12]
        out["plan"] = {"request": request, "spec": spec, "summary": app_spec.describe(spec), "features": features,
                       "seed": seed, "brief": brief, "code_brief": code_brief, "shared": shared}
        return out
    out["build"] = _make(me_conn, turn_id, request, spec, seed, brief, code_brief, app, history, shared, provider)
    return out


def _empty_reply(reply: str) -> dict:
    return {"reply": reply, "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
            "build": None, "build_error": None, "build_questions": None, "build_plan": None,
            "finish": None, "finish_error": None, "lookup": None}


def build_from_plan(me_conn, turn: dict, provider: LLMProvider) -> dict:
    """만들기 on a 기획서 card: make the app the plan describes (no chat call)."""
    source = chat_repo.get_chat_turn(me_conn, turn["plan_turn"])
    plan = ((source or {}).get("reply") or {}).get("build_plan")
    if not plan:
        return _empty_reply("기획서를 찾지 못했어요. 다시 말해 주세요.")
    history = _history(_earlier_turns(me_conn, turn["id"]))
    build = _make(me_conn, turn["id"], plan["request"], app_spec.validate_spec(plan["spec"]), plan.get("seed") or [],
                  plan.get("brief") or "", plan.get("code_brief") or "", None, history, bool(plan.get("shared")),
                  provider)
    reply = "기획서대로 만들었어요. 미리보기를 눌러 보고 '이대로 만들기'를 누르면 앱이 생겨요."
    if build.get("code_error"):
        reply += " 다만 시험 실행에서 다 되지 않은 게 있어요. 아래를 보고 그대로 만들거나 고칠 점을 말해 주세요."
    out = _empty_reply(reply)
    out["build"] = build
    return out


def _rounds_asked(earlier: list[dict]) -> tuple[int, bool]:
    """(rounds of questions asked in a row just before, whether a 기획서 came after the last request)."""
    rounds = 0
    for t in reversed(earlier):
        r = t.get("reply") or {}
        if r.get("build_plan") or r.get("build"):
            return rounds, bool(r.get("build_plan"))
        if not r.get("build_questions"):
            break
        rounds += 1
    return rounds, False


def reply_to(me_conn, turn: dict, provider: LLMProvider) -> dict:
    if turn.get("plan_turn"):
        return build_from_plan(me_conn, turn, provider)
    profile = profile_repo.get_profile(me_conn)
    earlier = _earlier_turns(me_conn, turn["id"])
    active = app_repo.list_apps(me_conn, status="active")
    apps = {a["id"]: a for a in active}
    records = {a["id"]: app_repo.list_records(me_conn, a["id"]) for a in active}
    history = _history(earlier)
    try:  # what the assistant said first (life.assistant.suggest.nudge), so "응, 해 줘" has something to go on
        from life.assistant.suggest import nudge

        said_first = nudge.history_text(me_conn, earlier[0]["created_at"] if earlier else None)
    except Exception as exc:  # noqa: BLE001 - the chat answers without it
        log.warning("chat: assistant messages unavailable: %s", exc)
        said_first = ""
    if said_first:
        history = said_first if history == "없음" else said_first + "\n" + history
    files = turn.get("attachments") or []
    images = attach.image_paths(files)
    photos = bool(images)
    # the documents' text counts as the member's words: a quote from a sent bill is checked
    said = "\n".join([t["message"] for t in earlier] + [turn["message"], attach.words_of(files)])
    prompt = render_prompt(
        "chat", today=config.today_local().isoformat(), dictionary=dictionary_text(),
        profile_lines=_profile_lines(profile), wanted=_wanted(me_conn, profile),
        apps=apps_text(active, records),
        past_apps=past_apps_text(me_conn, app_repo.list_apps(me_conn, status="archived", deleted=None), said),
        stocks=_stocks_text(me_conn), targets=_targets_text(), history=history,
        message=turn["message"] or "(글 없이 파일만 보냄)", attachments=attach.prompt_text(files))
    extra = {"images": images} if images else {}
    data = provider.run("chat", prompt, schema=load_schema("chat"), tier="mid", **extra).data
    cancel.check()  # stopped during the call: no ask, lookup or build after it
    reply = (data.get("reply") or "").strip() or "알려 주셔서 고마워요."

    ask_id = None
    ask = (data.get("ask") or "").strip() if isinstance(data.get("ask"), str) else ""
    if ask:
        ask_id = chat_repo.create_ask(me_conn, ask[:MAX_MESSAGE_CHARS])

    # A question the prompt's records cannot answer: search every record of every app the member
    # sees (wider and wider), and let the lookup's answer stand for the chat's "찾아볼게요".
    found = None
    wanted = lookup.clean_request(data.get("lookup"))
    if wanted is not None:
        chat_repo.set_chat_progress(me_conn, turn["id"], lookup.PROGRESS_SEARCH)
        try:
            done = lookup.run(me_conn, wanted, question=turn["message"], history=history, provider=provider,
                              progress=lambda text: chat_repo.set_chat_progress(me_conn, turn["id"], text))
            reply = done.pop("reply")
            found = done
        except LLMCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the rest of the turn still stands
            log.warning("chat: lookup failed: %s", exc)
            reply = LOOKUP_FAILED

    build = build_error = build_questions = build_plan = None
    req = data.get("build")
    if isinstance(req, dict) and isinstance(req.get("request"), str) and req["request"].strip():
        target = req.get("app_id")
        app = apps.get(target) if target is not None else None
        if target is not None and app is None:
            build_error = "고칠 앱을 찾지 못했어요."
        else:
            # A new app: up to MAX_ROUNDS rounds of questions, then a 기획서; "이대로 만들어 줘" skips
            # the questions, and a request after a 기획서 changes the plan without asking again.
            rounds, planned = _rounds_asked(earlier)
            may_ask = (app is None and rounds < MAX_ROUNDS and not planned
                       and SKIP_QUESTIONS not in turn["message"].replace("줘요", "줘"))
            try:
                done = _build(me_conn, turn["id"], req["request"].strip(), app, history, may_ask, provider,
                              round_no=rounds + 1)
                build, build_questions, build_error = done["build"], done["questions"], done["error"]
                build_plan = done["plan"]
                build_reply = done["reply"]
            except LLMCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - the rest of the turn still stands
                log.warning("chat: build call failed: %s", exc)
                build_error = "설계도를 만들지 못했어요. 잠시 뒤에 다시 말해 주세요."
                build_reply = ""
            if build_reply:
                reply = f"{reply}\n\n{build_reply}"

    finish = finish_error = None
    target = data.get("finish")
    if isinstance(target, int) and not isinstance(target, bool):
        if target not in apps:
            finish_error = "마무리할 앱을 찾지 못했어요."
        else:
            try:
                finish = _finish(me_conn, turn["id"], apps[target], turn["message"], profile, provider)
            except LLMCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - the rest of the turn still stands
                log.warning("chat: finish call failed: %s", exc)
                finish_error = "정리하지 못했어요. 잠시 뒤에 다시 말해 주세요."

    # The values the finish found join the chat's own; for the same field the finish's wins (it
    # read the whole project).
    values = {v["field"]: v for v in _clean_values(data, profile, said, photos)}
    values.update({v["field"]: v for v in (finish or {}).pop("values", None) or []})
    return {"reply": reply, "values": list(values.values()),
            "answers": _clean_answers(data, me_conn, said, photos), "ask_id": ask_id,
            "open": _clean_open(data.get("open"), apps), "records": _clean_records(data, apps, said, me_conn, photos),
            "build": build, "build_error": build_error, "build_questions": build_questions,
            "build_plan": build_plan,
            "finish": finish, "finish_error": finish_error, "lookup": found}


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
    build = reply.get("build")
    plan = reply.get("build_plan")
    if not build and not plan and not reply.get("build_error"):
        return
    from life.core.push import clip, send_push  # the web package sends; imported late like remind.py

    if plan and not build:
        spec = plan["spec"]
        title = "기획서가 준비됐어요"
        body = f"{spec.get('icon') or ''} {spec.get('name') or '앱'}: 보고 '만들기'를 누르거나 고칠 점을 말해 주세요.".strip()
    elif build:
        spec = build["spec"]
        name = f"{spec.get('icon') or ''} {spec.get('name') or '앱'}".strip()
        title = "고친 앱 미리보기가 준비됐어요" if build.get("app_id") else "새 앱 미리보기가 준비됐어요"
        if not build.get("screen"):
            body = f"{name}: 화면은 못 짰지만 설계는 준비됐어요."
        elif build.get("code_error"):
            body = f"{name}: 미리보기는 됐지만 시험 실행에서 안 된 게 있어요."
        elif build.get("app_id"):
            body = f"{name}: 눌러 보고 '이대로 고치기'를 누르면 바뀌어요."
        else:
            body = f"{name}: 눌러 보고 '이대로 만들기'를 누르면 앱이 생겨요."
    else:
        title, body = "앱을 만들지 못했어요", clip(reply["build_error"], 80)
    try:
        send_push(me_conn, {"title": title, "body": body, "url": f"/chat#turn-{turn_id}",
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
                reply = reply_to(me, turn, provider or get_provider())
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


def discard_build(me_conn, turn_id: int) -> dict:
    """만들기 취소: drop the app a finished turn proposed (its preview goes with it). The turn's
    other proposals stay to apply. Returns what was dropped."""
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    if turn is None:
        raise KeyError(turn_id)
    reply = turn.get("reply") or {}
    build = reply.get("build")
    if turn["status"] != "done" or turn.get("applied") is not None or not build:
        raise ChatStateError("이미 만들었거나 취소한 앱이에요.")
    spec = build.get("spec") or {}
    dropped = {"name": spec.get("name") or "앱", "icon": spec.get("icon") or "", "app_id": build.get("app_id")}
    chat_repo.set_chat_reply(me_conn, turn_id, {**reply, "build": None, "build_discarded": dropped})
    return dropped


# --- applying what the owner ticked ------------------------------------------------------------------


class ChatStateError(ValueError):
    """The turn cannot be applied: not finished, or applied before."""


def apply_turn(me_conn, turn_id: int, *, field_keys: list[str], question_ids: list[int],
               record_indexes: list[int], build: bool, seed: bool = True, finish: bool = False,
               shared: bool | None = None) -> dict:
    """Apply the values, answers, records (new, changed, removed) and app (with its starter
    records when `seed`) of a finished turn that the owner ticked, and finish the project when
    `finish`. A new app is shared with the family as `shared` says, else as the plan guessed."""
    chosen_fields = set(field_keys)
    chosen_questions = set(question_ids)
    chosen_records = set(record_indexes)
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    if turn is None:
        raise KeyError(turn_id)
    if turn["status"] != "done" or turn.get("applied") is not None:
        raise ChatStateError("이미 적용했거나 아직 답이 없는 대화예요.")
    reply = turn.get("reply") or {}

    values: dict[str, Any] = {}
    for v in reply.get("values") or []:
        if v["field"] in chosen_fields and v["field"] in fields.FIELD_BY_KEY:
            try:
                value = fields.validate_value(v["field"], v["value"])
            except ValueError:
                continue
            if value is not None:
                values[v["field"]] = value
    if values:
        profile_repo.set_profile_values(me_conn, values, source="chat")

    answered = []
    for a in reply.get("answers") or []:
        q = benefit_repo.get_question(me_conn, a["question_id"])
        if a["question_id"] in chosen_questions and q is not None and q["status"] == "open":
            benefit_repo.answer_question(me_conn, q["id"], a["answer"])
            answered.append(q["id"])

    recorded, changed, removed = [], [], []
    for index, rec in enumerate(reply.get("records") or []):
        if index not in chosen_records:
            continue
        app = app_repo.get_app(me_conn, rec["app_id"])
        if app is None or app["status"] != "active":
            continue
        action = rec.get("action") or "add"
        if action == "add":
            try:
                saved = app_store.add(me_conn, app, rec.get("collection") or app_spec.MAIN, rec["values"])
            except app_spec.SpecError:
                continue
            recorded.append(saved["id"])
            continue
        record = app_repo.get_record(me_conn, rec.get("record_id"))
        if record is None or record["app_id"] != app["id"]:
            continue  # gone since: nothing to change or remove
        if action == "change":
            try:
                app_store.update(me_conn, app, record, rec["values"], merge=True)
            except app_spec.SpecError:
                continue
            changed.append(record["id"])
        elif action == "remove":
            app_repo.delete_record(me_conn, record["id"])
            removed.append(record["id"])

    finished = None
    end = reply.get("finish")
    if finish and end:
        app = app_repo.get_app(me_conn, end["app_id"])
        if app is not None and app["status"] == "active":
            app_repo.finish_app(me_conn, app["id"], {k: end[k] for k in
                                                     ("title", "summary", "highlights", "facts", "written_on")})
            finished = app["id"]

    app_id = None
    seeded = 0
    plan = reply.get("build")
    if build and plan:
        spec = app_spec.validate_spec(plan["spec"])
        screen = app_screen.check_screen(plan["screen"]) if plan.get("screen") else None
        if plan.get("app_id") is not None:
            app = app_repo.get_app(me_conn, plan["app_id"])
            if app is not None and app["status"] == "active":
                app_repo.update_app(me_conn, app["id"], spec, screen)
                app_id = app["id"]
        else:
            app_id = app_repo.create_app(me_conn, spec, screen,
                                        shared=bool(plan.get("shared")) if shared is None else shared)
        if app_id is not None and plan.get("code"):
            from life.tools.appkit import code as app_code

            app_code.write_code(app_id, plan["code"])
        if app_id is not None and seed:
            seeded = app_store.add_seed(me_conn, app_id, plan.get("seed") or [])

    chat_repo.mark_chat_applied(me_conn, turn_id, {"fields": sorted(values), "questions": answered,
                                                  "records": recorded, "changed": changed, "removed": removed,
                                                  "app_id": app_id, "seeded": seeded, "finished": finished})
    return {"saved": len(values), "answered": len(answered), "recorded": len(recorded),
            "changed": len(changed), "removed": len(removed), "app_id": app_id, "seeded": seeded,
            "finished": finished, "profile_hash": profile_repo.profile_hash(me_conn)}


# --- worker ------------------------------------------------------------------------------------------

_lock = threading.Lock()
_threads: list[threading.Thread] = []
_stop = threading.Event()


CLEANUP_SECONDS = 3600  # how often the worker deletes uploads older than attach.KEEP_DAYS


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
