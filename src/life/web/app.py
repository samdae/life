"""FastAPI application. See docs/IMPLEMENTATION.md section 9.1."""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import os
import threading
import re
import urllib.parse
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import Body, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from life.core import config
from life.tools.appkit import code as app_code
from life.tools.appkit import jobs as app_jobs
from life.tools.appkit import project
from life.tools.appkit import runner as app_runner
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec
from life.tools.appkit import store as app_store
from life.tools.appkit import views as app_views
from life.core import family as family_repo
from life.core.db import kv, util as db_util
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core import push
from life.apps.benefits.repo import policy as policy_repo
from life.core.db.conn import OWNER_ID, connect_family, connect_member, connect_policy, init_all
from life.apps.benefits.pipeline import arrange  # pure code, no LLM client behind it: imported directly
from life.core.profile import fields
from life.core import auth, push
from life.core.web import fmt

log = logging.getLogger("life.web")

# A Windows registry can map .js to text/plain, which "nosniff" would then block.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("image/png", ".png")

WEB_DIR = Path(__file__).parent
STATIC_DIR = WEB_DIR / "static"
TEMPLATE_DIR = WEB_DIR / "templates"

CSP = "default-src 'self'; frame-ancestors 'none'"
PUBLIC_PATHS = {"/login", "/healthz", "/sw.js", "/manifest.webmanifest", "/favicon.ico"}
PUBLIC_PREFIXES = ("/static/", "/join/")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

RUN_STEPS = ("collect", "parse", "extract", "point", "match", "brief", "push")
STEP_LABELS = {
    "collect": "문서 수집", "parse": "문서 읽기", "extract": "항목 추출", "point": "관심사 정리",
    "match": "해당 여부 판정", "brief": "브리핑 만들기", "push": "알림 보내기",
}
DOMAIN_LABELS = {"tax": "세금", "benefit": "지원금·복지", "realestate": "부동산·대출",
                 "business": "사업자"}
RUN_STATUS_LABELS = {"running": "실행 중", "ok": "완료", "partial": "일부만 완료", "error": "오류"}
JOB_LABELS = {"daily": "매일 실행"}
STATE_VALUES = ("done", "ignored", "later", "using")
MAX_QUESTION_CHARS = 2000
DEFAULT_SNOOZE_DAYS = 7
MAX_AGAIN_DAYS = 730
FILTERED_PER_CATEGORY = 80  # newest first; older 비해당 rows of a big category are not listed
AGAIN_DAYS = 330  # 올해 함: a yearly step comes back after this many days
CHAT_TURNS_SHOWN = 20
KV_HOME = "home_screen"  # what / opens: the home (apps) or the briefing, chosen in 설정
HOME_CHOICES = ("apps", "briefing")
KV_COMING_SEEN = "coming_seen"  # {row key: its date}: 다가오는 일 rows the member marked 확인 (hidden until the date changes)
KV_APP_ORDER = "app_order"  # the member's order of the home's app icons (keys of _grid_items), set by dragging
KV_THEME = "theme"  # 화면 테마: follow the phone, light or dark; one choice for every device and app screen
THEME_CHOICES = ("system", "light", "dark")
USE_LABELS = {"once": "한 번 신청하면 끝", "repeat": "쓸 때마다 받는 혜택", "ongoing": "계속 받는 혜택",
              "yearly": "해마다 하는 일"}
USE_BADGES = {k: v for k, v in USE_LABELS.items() if k != "once"}

_STATIC_VERSIONS: dict[str, tuple[int, str]] = {}


def static_url(name: str) -> str:
    """The /static/ address of a file with a short hash of its content added. A phone, or the
    Cloudflare edge in front of it, then fetches the new file as soon as it changes instead of
    keeping an old copy."""
    path = STATIC_DIR / name
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return f"/static/{name}"
    known = _STATIC_VERSIONS.get(name)
    if known is None or known[0] != mtime:
        known = (mtime, hashlib.sha256(path.read_bytes()).hexdigest()[:10])
        _STATIC_VERSIONS[name] = known
    return f"/static/{name}?v={known[1]}"


templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.filters.update({
    "kdate": fmt.kdate, "dday": fmt.dday, "dday_class": fmt.dday_class,
    "kdatetime": fmt.kdatetime, "safe_url": fmt.safe_url, "group_int": fmt.group_int,
    "emph": fmt.emph, "ktokens": fmt.ktokens, "kstamp": fmt.kstamp,
})
templates.env.globals.update({
    "STEP_LABELS": STEP_LABELS, "RUN_STEPS": RUN_STEPS, "DOMAIN_LABELS": DOMAIN_LABELS,
    "USE_LABELS": USE_LABELS, "USE_BADGES": USE_BADGES,
    "AGAIN_DAYS": AGAIN_DAYS, "use_action": arrange.use_action, "frame_sandbox": app_screen.FRAME_SANDBOX,
    "static_url": static_url,
})


# --- calls into the pipeline package (imported lazily, replaceable in tests) -------------------


class PipelineUnavailable(Exception):
    """The pipeline package is missing or failed to import."""


_PIPELINE_MODULES = {
    "daily": "life.apps.benefits.pipeline.daily", "classify": "life.apps.benefits.pipeline.classify",
    "match": "life.apps.benefits.pipeline.match", "brief": "life.apps.benefits.pipeline.brief",
    "ask": "life.assistant.chat.ask", "chat": "life.assistant.chat.chat", "attach": "life.assistant.chat.attach",
    "remind": "life.assistant.briefing.remind", "nudge": "life.assistant.suggest.nudge",
}


def _pipeline_module(name: str):
    try:
        import importlib

        return importlib.import_module(_PIPELINE_MODULES[name])
    except Exception as exc:  # noqa: BLE001 - a broken import must not break the web app
        log.warning("pipeline module %s is unavailable: %s", name, exc)
        raise PipelineUnavailable(name) from exc


def _run_daily(steps):
    daily = _pipeline_module("daily")
    if steps is None:
        return daily.run_daily()
    return daily.run_daily(steps=list(steps))


_REAL_RUN_DAILY = _run_daily


def _submit_question(question: str, item_id: int | None, member_id: int) -> int:
    return _pipeline_module("ask").submit_question(question, item_id, member_id)


def _submit_chat(message: str, member_id: int, skip_wait: bool = False) -> int:
    return _pipeline_module("chat").submit_message(message, member_id, skip_wait=skip_wait)


def _start_worker() -> None:
    _pipeline_module("ask").start_worker()
    _pipeline_module("chat").start_worker()
    _pipeline_module("remind").start_worker()
    _pipeline_module("nudge").start_worker()
    app_jobs.start_worker()
    try:
        from life.apps.stocks import trend

        trend.start_worker()
    except Exception as exc:  # noqa: BLE001 - the rest of life still works
        log.warning("stock trend worker did not start: %s", exc)


def _normalize_until(raw: str | None) -> str | None:
    try:
        return _pipeline_module("classify").normalize_until(raw)
    except PipelineUnavailable:
        return None


def _kind_info() -> tuple[dict, tuple]:
    """(KIND_LABELS, HIDEABLE_KINDS) of the classify module, empty when it cannot be imported."""
    try:
        classify = _pipeline_module("classify")
    except PipelineUnavailable:
        return {}, ()
    return classify.KIND_LABELS, classify.HIDEABLE_KINDS


def _pending_count(policy_conn, me_conn) -> int:
    """Items waiting for a verdict. Zero (banner hidden) when the pipeline cannot answer."""
    try:
        return int(_pipeline_module("match").pending_count(policy_conn, me_conn) or 0)
    except Exception as exc:  # noqa: BLE001
        log.debug("pending_count unavailable: %s", exc)
        return 0


# --- connections ----------------------------------------------------------------------------------


def policy_db():
    conn = connect_policy()
    try:
        yield conn
    finally:
        conn.close()


def me_db(request: Request):
    """The logged-in member's connection (their own file with the family's attached)."""
    member = getattr(request.state, "member", None)
    if member is None:  # only the gate's logged-in requests may ask for it
        raise RuntimeError("me_db needs a logged-in member")
    conn = connect_member(member["id"])
    try:
        yield conn
    finally:
        conn.close()


def family_db():
    conn = connect_family()
    try:
        yield conn
    finally:
        conn.close()


def member_of(request: Request) -> dict:
    return request.state.member


# --- small helpers ----------------------------------------------------------------------------------


def _is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def _json_error(status: int, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": message, **extra}, status_code=status)


def theme_of(request: Request) -> str:
    """The logged-in member's 화면 테마 from 설정; "system" when unset, before login (the login and
    invitation pages follow the phone) or when there is no data home yet."""
    theme = getattr(request.state, "theme", None)
    if theme is None:
        member = getattr(request.state, "member", None)
        try:
            if member is not None:
                me = connect_member(member["id"])
                try:
                    theme = kv.get(me, KV_THEME)
                finally:
                    me.close()
        except Exception:  # noqa: BLE001 - before setup there is nothing to read: the phone decides
            theme = None
        theme = theme or "system"
        request.state.theme = theme
    return theme if theme in THEME_CHOICES else "system"


def render(request: Request, name: str, *, status: int = 200, tab: str | None = None,
           **context: Any) -> Response:
    context["tab"] = tab
    context.setdefault("theme", theme_of(request))
    context.setdefault("member", getattr(request.state, "member", None))
    return templates.TemplateResponse(request, name, context, status_code=status)


def _setup_page(request: Request) -> Response:
    return render(request, "setup.html", status=503, bare=True)


def _error_page(request: Request, status: int, message: str, *, detail: str | None = None) -> Response:
    return render(request, "error.html", status=status, message=message, detail=detail, tab=None)


SERVER_ERROR = "서버에서 오류가 났어요."
SERVER_ERROR_DETAIL = "잠시 뒤에 다시 시도해 주세요. 계속되면 PC의 logs 폴더에 있는 server.log를 확인하세요."
SHORT_PASSWORD_OUTSIDE = ("비밀번호가 짧아서 Cloudflare Access를 거치지 않은 외부 접속에서는 로그인을 막아 두었어요. "
                          "Access를 거쳐 들어오거나, PC에서 scripts\\life.ps1 set-password 로 "
                          "10자 이상으로 바꾸세요.")


# --- gate: headers, X-Life rule and login -----------------------------------------------------------


def _is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


async def _gate(request: Request, call_next):
    path = request.url.path
    if _is_api(request) and request.method not in SAFE_METHODS \
            and request.headers.get("x-life") != "1":
        return _json_error(403, "허용되지 않은 요청이에요.")
    if _is_public(path):
        return await call_next(request)
    family = connect_family()
    try:
        password_set = auth.has_password(family)
        member = auth.session_member(request, family) if password_set else None
    finally:
        family.close()
    if not password_set:
        if _is_api(request):
            return _json_error(503, "비밀번호가 아직 정해지지 않았어요. scripts\\life.ps1 set-password 를 실행하세요.")
        return _setup_page(request)
    request.state.member = member
    if member is None:
        if _is_api(request):
            return _json_error(401, "로그인이 필요해요.")
        target = path + (f"?{request.url.query}" if request.url.query else "")
        location = "/login" if target == "/" else f"/login?next={quote(target, safe='')}"
        return RedirectResponse(location, status_code=303)
    return await call_next(request)


async def security_middleware(request: Request, call_next):
    try:
        response = await _gate(request, call_next)
    except Exception:  # noqa: BLE001 - an unhandled error still gets the headers and a readable page
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        if _is_api(request):
            response = _json_error(500, SERVER_ERROR)
        else:
            response = _error_page(request, 500, SERVER_ERROR, detail=SERVER_ERROR_DETAIL)
    if "content-security-policy" not in response.headers:  # an app frame sets its own, stricter one
        response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# --- view builders ----------------------------------------------------------------------------------


def _field_view(f: fields.Field, value: Any) -> dict:
    """Everything a template needs to draw one input and to tell later whether it changed."""
    display = ""
    if value is not None:
        if f.type == "money":
            display = fmt.group_int(value)
        elif f.type in ("yearlist", "intlist"):
            display = ", ".join(str(v) for v in value)
        elif f.type not in ("multichoice", "bool"):
            display = str(value)
    return {
        "key": f.key, "label": f.label, "type": f.type, "options": list(f.options),
        "help": f.help, "unit": f.unit, "value": value, "display": display,
        "initial_json": json.dumps(value, ensure_ascii=False),
        "bool_choice": "" if value is None else ("true" if value else "false"),
        "none_checked": f.type == "yearlist" and value == [],
        "children_toggle": f.key == "children_birth_years",
        "household": f.key in fields.HOUSEHOLD_KEYS,
    }


def _share_of(me_conn) -> dict:
    """fields.completeness() of the member's profile, with the 30% as a whole number."""
    return {**fields.completeness(profile_repo.get_profile(me_conn)),
            "least_percent": round(fields.BENEFIT_MIN_SHARE * 100)}


def share_text(share: dict) -> str:
    """One line on the 30% rule (DESIGN 4 "가족") for a fields.completeness() result."""
    least = round(fields.BENEFIT_MIN_SHARE * 100)
    if share["enough"]:
        return "혜택을 찾고 있어요. 더 채울수록 판정이 정확해져요."
    return f"{least}%부터 혜택을 찾아요. {share['needed']}개만 더 채우면 돼요."


def _member_profile(me_conn, member_id: int) -> dict:
    """Another member's profile (their own values and the household's)."""
    if db_util.member_of(me_conn) == member_id:
        return profile_repo.get_profile(me_conn)
    other = connect_member(member_id)
    try:
        return profile_repo.get_profile(other)
    finally:
        other.close()


def _family_view(me_conn, member: dict) -> dict:
    """설정 > 가족: every member with how far their profile is (the 30% rule), the open invites
    for the admin."""
    members = []
    for m in family_repo.list_members(me_conn):
        share = fields.completeness(_member_profile(me_conn, m["id"]))
        members.append({"id": m["id"], "name": m["name"], "is_admin": m["is_admin"], "is_me": m["id"] == member["id"],
                        "percent": share["percent"], "enough": share["enough"],
                        "last_login_at": m["last_login_at"], "has_password": m["has_password"]})
    return {"members": members, "me": member, "invite_days": family_repo.INVITE_DAYS,
            "invites": family_repo.list_invites(me_conn) if member["is_admin"] else []}


TASK_LABELS = {"build": "앱 만들기", "build_screen": "앱 만들기", "chat": "채팅", "judge": "판정"}


def _model_usage_view() -> list[dict]:
    """설정 > 모델 사용량 (admin): Codex and Claude, what each runs and how much it used."""
    from life.core.llm import usage
    from life.core.llm.provider import claude_tasks

    cfg = config.settings()
    tasks = claude_tasks() if cfg.llm_provider == "codex" else frozenset()
    claude_role = ("전부" if cfg.llm_provider == "claude" else
                   ", ".join(dict.fromkeys(TASK_LABELS.get(t, t) for t in sorted(tasks))) or "쓰지 않음")
    codex_role = "쓰지 않음" if cfg.llm_provider != "codex" else ("그 밖의 전부" if tasks else "전부")
    roles = {"codex": ("Codex", codex_role, "ChatGPT 구독 한도(주간, TradingAgents와 같이 씀)"),
             "claude": ("Claude", claude_role, "Claude API 크레딧(월 $200)")}
    return [{**row, "label": roles[row["key"]][0], "role": roles[row["key"]][1], "paid_by": roles[row["key"]][2]}
            for row in usage.summary()]


def _invite_url(request: Request, token: str) -> str:
    base = config.settings().public_url or str(request.base_url)
    return f"{base.rstrip('/')}/join/{token}"


def _profile_groups(profile: dict) -> list[dict]:
    groups = []
    for key, label in fields.GROUPS:
        views = [_field_view(f, profile.get(f.key)) for f in fields.INPUT_FIELDS if f.group == key]
        if views:
            filled = sum(1 for v in views if v["value"] is not None)
            groups.append({"key": key, "label": label, "fields": views,
                           "filled": filled, "total": len(views)})
    return groups


def _grader(me):
    """(grade_of(tags), chips_of(tags)) with the hidden kinds and profile of now, or None."""
    try:
        classify = _pipeline_module("classify")
    except PipelineUnavailable:
        return None
    profile = profile_repo.get_profile(me)
    hidden = classify.hidden_kinds(me)
    return (lambda tags: classify.grade_of(tags, profile, hidden)), classify.chips_of


MARK_LABELS = {"done": "신청함", "using": "쓰는 중"}


def _others_marks(me_conn) -> dict[int, list[dict]]:
    """{item_id: [{name, state, label}]}: what the rest of the family marked (DESIGN 4 "가족")."""
    member = db_util.member_of(me_conn)
    if member is None:
        return {}
    return {item_id: [{**m, "label": f"{m['name']} {MARK_LABELS.get(m['state'], '')}".strip()} for m in rows]
            for item_id, rows in family_repo.others_marks(me_conn, member).items()}


def _briefing_view(policy, me, briefing: dict) -> dict:
    """A daily briefing as tiers (how useful, arrange.TIERS) holding categories (what about),
    without the entries the user has already handled or that are left out (not settled, the
    application period over). Grades, tiers, categories and the left-out check are worked out
    again on every view, so hiding a kind or a passing deadline shows at once, without building
    the briefing again. Only daily briefings are shown: past briefings have no page (2026-12-08:
    nobody compares one day's list with another's)."""
    body = briefing.get("body") or {}
    today_d = config.today_local()
    today = today_d.isoformat()
    states = benefit_repo.get_item_states(me)
    marks = _others_marks(me)
    grader = _grader(me)
    urgent_until = (today_d + timedelta(days=config.settings().urgent_days)).isoformat()
    items: dict[Any, dict | None] = {}

    def item_of(item_id):
        if item_id not in items:
            items[item_id] = policy_repo.get_item(policy, item_id) if item_id else None
        return items[item_id]

    by_level: dict[str, list[dict]] = {}
    hidden = 0
    left_out = body.get("left_out") or 0  # left out when it was built
    summary = {"urgent": 0, "fresh": 0, "changed": 0}
    for section in body.get("sections") or []:
        sid = section.get("id")
        for entry in section.get("entries") or []:
            if benefit_repo.state_hides(states.get(entry.get("item_id")), today):
                hidden += 1
                continue
            item = item_of(entry.get("item_id"))
            if arrange.left_out_reason(item, today):
                left_out += 1
                continue
            entry = dict(entry)
            # Briefings built before 2026-12-08 have no flags or category: the section says it.
            entry.setdefault("fresh", sid == "new")
            entry.setdefault("changed", sid == "changed")
            entry["category"] = (arrange.category_of(item) if item is not None
                                 else entry.get("category") or arrange.OTHER_CATEGORY)
            entry["others"] = marks.get(entry.get("item_id"), [])
            if grader is not None:
                grade_of, chips_of = grader
                entry["grade"] = grade_of(entry.get("tags"))
                entry["chips"] = chips_of(entry.get("tags"))
            level = arrange.tier_of(entry.get("verdict"), entry.get("grade"))
            if level != "reference":
                due = entry.get("due")
                summary["urgent"] += bool(due and today <= due <= urgent_until)
                summary["fresh"] += bool(entry["fresh"])
                summary["changed"] += bool(entry["changed"])
            by_level.setdefault(level, []).append(entry)
    try:
        entry_order = _pipeline_module("brief").entry_order
    except (PipelineUnavailable, AttributeError):
        entry_order = None
    groups = []
    for level in arrange.TIERS:
        entries = by_level.get(level["id"]) or []
        if not entries:
            continue
        if entry_order is not None:
            entries.sort(key=entry_order)
        cats = arrange.group_by_category(entries, lambda e: e["category"])
        if entry_order is not None:
            # The category holding the most useful entry (grade, importance, due) comes first;
            # among equals the bigger one (the order group_by_category gave, kept by a stable sort).
            cats.sort(key=lambda c: entry_order(c["rows"][0])[:4])
        groups.append({**level, "count": len(entries),
                       "categories": [{"name": c["name"], "entries": c["rows"]} for c in cats]})
    return {"briefing": briefing, "groups": groups, "hidden": hidden,
            "left_out": left_out, "summary": summary,
            "open_questions": body.get("open_questions") or 0,
            "generated_at": body.get("generated_at")}


def _wallet_cards(policy, me) -> list[dict]:
    """The benefits in use, flagged ones (ended, ending soon, no longer applicable) first."""
    today = config.today_local()
    today_s = today.isoformat()
    soon = (today + timedelta(days=config.settings().wallet_notice_days)).isoformat()
    cards = []
    for item_id, state in benefit_repo.get_item_states(me).items():
        if state["state"] != "using":
            continue
        item = policy_repo.get_item(policy, item_id)
        if item is None:
            continue
        match = benefit_repo.latest_match_for_item(me, item_id)
        until = state.get("until_day")
        card = {"item": item, "match": match, "use": (match or {}).get("tags") or {}, "until": until,
                "ended": bool(until and until < today_s),
                "ending": bool(until and today_s <= until <= soon),
                "not_applicable": bool(match and match["verdict"] == "비해당"),
                "item_ended": item["status"] == "종료"}
        card["flagged"] = any(card[k] for k in ("ended", "ending", "not_applicable", "item_ended"))
        cards.append(card)
    cards.sort(key=lambda c: (not c["flagged"], c["until"] or "9999-12-31", c["item"]["title"]))
    return cards


BENEFITS_APP = {"name": "정부 혜택", "icon": "🏛️", "color": "teal", "url": "/benefits"}
STOCKS_APP = {"name": "주식칼럼", "icon": "📈", "color": "blue", "url": "/stocks"}
GANT_DOWN = "GANT가 꺼져 있어서 컬럼을 불러오지 못했어요. PC에서 GANT(TradingAgents V4)가 켜져 있는지 확인해 주세요."
HUB_TOP_ENTRIES = 3


def _coming_seen(me, today) -> dict[str, str]:
    """The rows the member marked 확인, without those whose day has passed (kept small)."""
    try:
        seen = json.loads(kv.get(me, KV_COMING_SEEN) or "{}")
    except ValueError:
        seen = {}
    today_s = today.isoformat()
    return {k: d for k, d in seen.items() if isinstance(d, str) and d >= today_s} if isinstance(seen, dict) else {}


def _coming_rows(me, view: dict | None, wallet: list[dict], today) -> list[dict]:
    """What is coming across the apps, for the top of the home and the briefing: the coming
    records of the owner's apps (life.tools.appkit.project; past days are not shown, 2026-12-10), the
    deadlines of the benefits briefing within urgent_days (not 참고), and benefits in use that end
    soon. By date. A row the member marked 확인 stays hidden (its key holds its date, so a moved
    date shows it again)."""
    rows = []
    for a in app_repo.list_apps(me, status="active"):
        records = app_repo.list_records(me, a["id"])
        for e in project.upcoming(a, records, today):
            rows.append({"key": f"a{e['app_id']}-r{e['record_id']}-{e['date']}", "date": e["date"], "days": e["days"],
                         "title": e["title"], "icon": e["icon"] or "📋",
                         "source": e["app_name"], "url": f"/apps/{e['app_id']}"})
    today_s = today.isoformat()
    until = (today + timedelta(days=config.settings().urgent_days)).isoformat()
    seen: set = set()
    for g in (view or {}).get("groups") or []:
        if g.get("folded"):
            continue
        for c in g["categories"]:
            for e in c["entries"]:
                due = e.get("due")
                if due and today_s <= due <= until and e.get("item_id") not in seen:
                    seen.add(e.get("item_id"))
                    rows.append({"key": f"i{e['item_id']}-due-{due}", "date": due,
                                 "days": (date.fromisoformat(due) - today).days,
                                 "title": e.get("headline") or e.get("title") or "", "icon": BENEFITS_APP["icon"],
                                 "source": f"{BENEFITS_APP['name']} · 신청 기한", "url": f"/items/{e['item_id']}"})
    for c in wallet:
        if c["ending"] and c["item"]["id"] not in seen and c["until"] >= today_s:
            rows.append({"key": f"i{c['item']['id']}-end-{c['until']}", "date": c["until"],
                         "days": (date.fromisoformat(c["until"]) - today).days,
                         "title": c["item"]["title"], "icon": BENEFITS_APP["icon"], "source": f"{BENEFITS_APP['name']} · 쓰는 기간 끝남",
                         "url": f"/items/{c['item']['id']}"})
    hidden = _coming_seen(me, today)
    rows = [r for r in rows if r["key"] not in hidden]
    rows.sort(key=lambda r: (r["date"], r["title"]))
    return rows


def _grid_items(me, apps: list[dict], open_questions: int) -> list[dict]:
    """The home's app icons in the member's order (KV_APP_ORDER; new ones at the end in the
    default order: the built-in apps, then the member's apps by id)."""
    items = [{"key": "benefits", "url": BENEFITS_APP["url"], "icon": BENEFITS_APP["icon"], "name": BENEFITS_APP["name"],
              "color": BENEFITS_APP["color"], "badge": open_questions, "badge_label": f"질문 {open_questions}개"},
             {"key": "stocks", "url": STOCKS_APP["url"], "icon": STOCKS_APP["icon"], "name": STOCKS_APP["name"],
              "color": STOCKS_APP["color"], "badge": 0, "badge_label": ""}]
    items += [{"key": f"app{a['id']}", "url": f"/apps/{a['id']}", "icon": a.get("icon") or "📋", "name": a["name"],
               "color": a["spec"].get("color") or "green", "badge": 0, "badge_label": ""} for a in apps]
    try:
        order = json.loads(kv.get(me, KV_APP_ORDER) or "[]")
    except ValueError:
        order = []
    rank = {k: i for i, k in enumerate(order)} if isinstance(order, list) else {}
    return sorted(items, key=lambda it: (rank.get(it["key"], len(rank)), items.index(it)))


def _app_cards(policy, me, today) -> list[dict]:
    """Each active app the owner made, as the briefing shows it: progress, what is next, this
    week's counts and how many benefits relate to it."""
    cards = []
    for a in app_repo.list_apps(me, status="active"):
        records = app_repo.list_records(me, a["id"])
        cards.append({"app": a, "count": len(records), "progress": project.progress(a, records),
                      "next": project.next_due(a, records, today), "week": project.week(a, records, today),
                      "related": len(_related_benefits(policy, me, a["spec"]))})
    return cards


def _related_benefits(policy, me, spec: dict) -> list[dict]:
    """Benefits judged 해당 or 불확실 (current version, not marked 관심 없음) whose title, other
    names or summary has one of the app's words (life.tools.appkit.project.terms): 해당 first, then the
    more important."""
    if not project.terms(spec):
        return []
    states = benefit_repo.get_item_states(me)
    seen: set[int] = set()
    out = []
    for match in sorted(benefit_repo.list_matches(me, verdicts=["해당", "불확실"]), key=lambda m: -m["id"]):
        item_id = match["item_id"]
        if item_id in seen:
            continue
        seen.add(item_id)
        item = policy_repo.get_item(policy, item_id)
        if item is None or item["status"] not in policy_repo.CURRENT_STATUSES \
                or match["item_version"] != item["current_version"]:
            continue
        state = states.get(item_id)
        if (state or {}).get("state") == "ignored":
            continue
        if project.relates(spec, item["title"], item.get("aliases") or [], item.get("summary") or ""):
            out.append({"item": item, "match": match, "state": state})
    out.sort(key=lambda r: (r["match"]["verdict"] != "해당", -(r["match"].get("importance") or 0),
                            r["item"]["title"]))
    return out


WALLET_FLAGGED = "먼저 볼 것"


def _wallet_groups(cards: list[dict]) -> list[dict]:
    """Flagged cards (ended, ending soon, no longer applicable) first as one group, then the rest
    by category."""
    flagged = [c for c in cards if c["flagged"]]
    groups = [{"name": WALLET_FLAGGED, "rows": flagged}] if flagged else []
    return groups + arrange.group_by_category([c for c in cards if not c["flagged"]],
                                              lambda c: arrange.category_of(c["item"]))


def _is_current_version_match(match: dict, item: dict) -> bool:
    return match["item_version"] == item["current_version"]


def _match_is_stale(me_conn, match: dict | None, item: dict) -> bool:
    """The verdict on the page no longer stands: the item, the profile or the calendar moved on."""
    if not match:
        return False
    if not _is_current_version_match(match, item):
        return True
    profile = profile_repo.get_profile(me_conn)
    if not profile:
        return False  # nothing is judged without a profile, so nothing is waiting either
    try:
        return not _pipeline_module("match").is_valid(match, profile, config.today_local())
    except Exception as exc:  # noqa: BLE001
        log.debug("is_valid unavailable: %s", exc)
        return False


# --- HTML routes ------------------------------------------------------------------------------------


def _register_pages(app: FastAPI) -> None:
    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript",
                            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

    @app.get("/favicon.ico")
    def favicon():
        return FileResponse(STATIC_DIR / "icons" / "favicon.ico", media_type="image/x-icon",
                            headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/manifest.webmanifest")
    def manifest():
        return FileResponse(STATIC_DIR / "manifest.webmanifest",
                            media_type="application/manifest+json",
                            headers={"Cache-Control": "no-cache"})

    # ---- login ----

    def _login_members(family) -> list[dict]:
        return [m for m in family_repo.list_members(family) if m["has_password"]]

    def _login_page(request: Request, family, *, target: str, status: int = 200,
                    error: str | None = None, chosen: int | None = None) -> Response:
        members = [{"id": m["id"], "name": m["name"]} for m in _login_members(family)]
        return render(request, "login.html", status=status, bare=True, next=target, error=error,
                      members=members, chosen=chosen)

    @app.get("/login")
    def login_page(request: Request, next: str = "/", family=Depends(family_db)):
        if not auth.has_password(family):
            return _setup_page(request)
        if auth.is_logged_in(request, family):
            return RedirectResponse(auth.safe_next(next), status_code=303)
        return _login_page(request, family, target=auth.safe_next(next))

    @app.post("/login")
    async def login_submit(request: Request, family=Depends(family_db)):
        if not auth.has_password(family):
            return _setup_page(request)
        form = await request.form()
        password = str(form.get("password") or "")
        target = auth.safe_next(str(form.get("next") or "/"))
        members = _login_members(family)
        chosen = str(form.get("member") or "")
        member = members[0] if len(members) == 1 else None
        for m in members:
            if str(m["id"]) == chosen:
                member = m
        if member is None:
            return _login_page(request, family, target=target, status=400, error="누구인지 골라 주세요.")
        if auth.too_short_for_public(family, request, member["id"]):
            return _login_page(request, family, target=target, status=403, error=SHORT_PASSWORD_OUTSIDE,
                               chosen=member["id"])
        address = auth.client_address(request)
        if auth.is_locked_out(address):
            return _login_page(request, family, target=target, status=429, chosen=member["id"],
                               error="로그인에 여러 번 실패했어요. 15분 뒤에 다시 시도하세요.")
        if not auth.check_password(family, password, member["id"]):
            auth.record_failure(address)
            return _login_page(request, family, target=target, status=401, chosen=member["id"],
                               error="비밀번호가 맞지 않아요.")
        auth.clear_failures(address)
        family_repo.touch_login(family, member["id"])
        response = RedirectResponse(target, status_code=303)
        auth.set_session_cookie(response, request, member)
        return response

    # ---- joining the family with an invitation link ----

    def _join_page(request: Request, *, token: str | None, invite: dict | None, status: int = 200,
                   error: str | None = None, name: str | None = None) -> Response:
        return render(request, "join.html", status=status if invite else 404, bare=True, token=token,
                      invite=invite, error=error,
                      join_name=name if name is not None else (invite or {}).get("name", ""),
                      min_length=auth.min_password_length(),
                      least_percent=round(fields.BENEFIT_MIN_SHARE * 100))

    @app.get("/join/{token}")
    def join_page(request: Request, token: str, family=Depends(family_db)):
        invite = family_repo.find_invite(family, token)
        return _join_page(request, token=token, invite=invite)

    @app.post("/join/{token}")
    async def join_submit(request: Request, token: str, family=Depends(family_db)):
        """A new member: their row, password and own file, then they are logged in."""
        invite = family_repo.find_invite(family, token)
        if invite is None:
            return _join_page(request, token=None, invite=None)
        form = await request.form()
        raw_name = str(form.get("name") or "")
        password = str(form.get("password") or "")
        try:
            name = family_repo.clean_name(raw_name)
        except ValueError as exc:
            return _join_page(request, token=token, invite=invite, status=400, error=str(exc), name=raw_name)
        problem = auth.validate_new_password(password)
        if problem is None and password != str(form.get("password2") or ""):
            problem = "두 번 적은 비밀번호가 달라요."
        if problem:
            return _join_page(request, token=token, invite=invite, status=400, error=problem, name=name)
        if not family_repo.claim_invite(family, invite["id"]):  # the same link was used a moment ago
            return _join_page(request, token=None, invite=None)
        member_id = family_repo.add_member(family, name)
        family_repo.set_invite_member(family, invite["id"], member_id)
        auth.set_password(family, password, member_id)
        connect_member(member_id).close()  # their own file
        family_repo.touch_login(family, member_id)
        log.info("member %s joined", member_id)
        response = RedirectResponse("/profile?welcome=1", status_code=303)
        auth.set_session_cookie(response, request, family_repo.get_member(family, member_id))
        return response

    @app.post("/logout")
    def logout():
        response = RedirectResponse("/login", status_code=303)
        auth.clear_session_cookie(response)
        return response

    # ---- the first screen, the home, the briefing, the chat ----

    @app.get("/")
    def first_screen(request: Request, say: str | None = None, policy=Depends(policy_db), me=Depends(me_db)):
        """The home (widgets and every app) or the briefing, as chosen in 설정. Links made when
        the chat was here (/?say=...) go on to the chat."""
        if say is not None:
            return RedirectResponse("/chat?" + urlencode({"say": say}), status_code=303)
        if kv.get(me, KV_HOME) == "briefing":
            return _briefing_page(request, policy, me)
        return _home_page(request, policy, me)

    @app.get("/chat")
    def chat_home(request: Request, say: str | None = None, policy=Depends(policy_db), me=Depends(me_db)):
        turns = list(reversed(chat_repo.list_chat_turns(me, limit=CHAT_TURNS_SHOWN)))
        asks, app_names = {}, {}
        try:
            attach = _pipeline_module("attach")
        except PipelineUnavailable:
            attach = None
        for turn in turns:
            for a in turn.get("attachments") or []:
                a["gone"] = attach is None or attach.path_of(a) is None
            reply = turn.get("reply") or {}
            if reply.get("ask_id"):
                asks[reply["ask_id"]] = chat_repo.get_ask(me, reply["ask_id"])
            for made in ((turn.get("applied") or {}).get("app_id"), (turn.get("applied") or {}).get("finished")):
                if made and made not in app_names:
                    row = app_repo.get_app(me, made)
                    app_names[made] = row["name"] if row else ""
        try:
            chat = _pipeline_module("chat")
            stages = {t["id"]: chat.build_stage(t) for t in turns}
            build_steps = chat.BUILD_STEPS
        except PipelineUnavailable:
            stages, build_steps = {}, ()
        # a waiting turn that waits for an earlier unfinished one says so
        behind, pending = set(), False
        for t in turns:
            if t["status"] == "queued" and pending and not t.get("skip_wait"):
                behind.add(t["id"])
            pending = pending or t["status"] in ("queued", "running")
        nudges_before, nudges_after = _chat_nudges(me, turns)
        plans_built = {t["plan_turn"] for t in turns if t.get("plan_turn")}
        return render(request, "chat.html", tab="chat", turns=turns, asks=asks, app_names=app_names,
                      nudges_before=nudges_before, nudges_after=nudges_after, plans_built=plans_built,
                      stages=stages, behind=behind, build_steps=build_steps,
                      counts=_hub(policy, me)["counts"], profile_empty=not profile_repo.get_profile(me),
                      open_questions=len(benefit_repo.list_questions(me, status="open")),
                      family_size=len(family_repo.list_members(me)), say=(say or "")[:200])

    def _unseen_nudge(me, today: date) -> dict | None:
        try:
            return _pipeline_module("nudge").unseen(me, today)
        except PipelineUnavailable:
            return None

    def _chat_nudges(me, turns: list[dict]) -> tuple[dict[int, list[dict]], list[dict]]:
        """The assistant's messages among the chat's turns, by time (each before the first turn
        sent after it), from the first turn shown (or the last 14 days); they count as seen."""
        try:
            nudge = _pipeline_module("nudge")
        except PipelineUnavailable:
            return {}, []
        since = turns[0]["created_at"] if turns else (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
        shown = list(reversed(nudge.list_nudges(me, since=since, limit=30)))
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

    def _latest_briefing(me) -> tuple[dict | None, str | None]:
        briefing = benefit_repo.get_briefing(me, day=config.today_local().isoformat())
        if briefing is not None:
            return briefing, None
        briefing = benefit_repo.get_briefing(me)
        note = f"오늘 혜택 브리핑은 아직 없어서 {fmt.kdate(briefing['day'])} 것을 보여드려요." if briefing else None
        return briefing, note

    def _sys_page(request: Request, name: str, me, sys_tab: str | None, **context: Any) -> Response:
        """A page of the 정부 혜택 app: app mode, its numbers on top and its pages in a sheet
        under its own tabs (sysapp.html)."""
        latest = benefit_repo.get_briefing(me)
        using = sum(1 for s in benefit_repo.get_item_states(me).values() if s["state"] == "using")
        context.setdefault("share", _share_of(me))
        return render(request, name, tab="apps", app_mode=True, sys_app=BENEFITS_APP, sys_tab=sys_tab,
                      sys_questions=len(benefit_repo.list_questions(me, status="open")),
                      sys_counts={"benefits": int((latest or {}).get("notify_count") or 0), "using": using},
                      **context)

    def _hub(policy, me) -> dict:
        """What the home and the briefing show, and the counts the chat's header carries: what is
        coming in every app, the benefits briefing with its top entries, the wallet."""
        today = config.today_local()
        briefing, note = _latest_briefing(me)
        view = _briefing_view(policy, me, briefing) if briefing else None
        wallet = _wallet_cards(policy, me)
        top = []
        for g in (view or {}).get("groups") or []:
            if not g.get("folded"):
                top += [e for c in g["categories"] for e in c["entries"]]
        coming = _coming_rows(me, view, wallet, today)
        profile_empty = not profile_repo.get_profile(me)
        share = _share_of(me)
        questions = len(benefit_repo.list_questions(me, status="open"))
        return {"today": today, "note": note, "view": view, "coming": coming,
                "top": top[:HUB_TOP_ENTRIES], "shown": len(top), "wallet": wallet,
                "wallet_flagged": sum(1 for c in wallet if c["flagged"]),
                "profile_empty": profile_empty, "share": share, "benefits_app": BENEFITS_APP,
                "stocks_app": STOCKS_APP,
                "open_questions": questions, "nudge": _unseen_nudge(me, today),
                "pending": _pending_count(policy, me) if share["enough"] else 0,
                "counts": {"todo": len(coming), "questions": questions,
                           "benefits": int((briefing or {}).get("notify_count") or 0)}}

    def _briefing_page(request: Request, policy, me) -> Response:
        today = config.today_local()
        return render(request, "briefing.html", tab="briefing", cards=_app_cards(policy, me, today),
                      **_hub(policy, me))

    def _home_page(request: Request, policy, me) -> Response:
        hub = _hub(policy, me)
        cards = _app_cards(policy, me, hub["today"])
        past = sorted(app_repo.list_apps(me, status="archived"),
                      key=lambda a: a.get("finished_at") or a["updated_at"], reverse=True)
        return render(request, "home.html", tab="apps", apps=[c["app"] for c in cards], cards=cards,
                      grid=_grid_items(me, [c["app"] for c in cards], hub["open_questions"]),
                      ring=next((c for c in cards if c["progress"]), None), past=past, **hub)

    @app.get("/briefing")
    def briefing_hub(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        """The master briefing: what is coming in every app, then a part per app (정부 혜택
        first, then the apps the owner made)."""
        return _briefing_page(request, policy, me)

    @app.get("/benefits")
    def benefits_home(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        """The 정부 혜택 app: the benefits briefing as tiers and categories."""
        briefing, note = _latest_briefing(me)
        profile_empty = not profile_repo.get_profile(me)
        share = _share_of(me)
        return _sys_page(request, "benefits.html", me, "home", note=note, profile_empty=profile_empty,
                         view=_briefing_view(policy, me, briefing) if briefing else None,
                         wallet=_wallet_cards(policy, me), share=share,
                         pending=_pending_count(policy, me) if share["enough"] else 0)

    # ---- 주식칼럼 (life/stocks) ----

    def _stocks_page(request: Request, name: str, stocks_tab: str, **context: Any) -> Response:
        return render(request, name, tab="apps", app_mode=True, sys_app=STOCKS_APP, stocks_tab=stocks_tab,
                      **context)

    @app.get("/stocks")
    def stocks_columns(request: Request, q: str = "", tag: str = "", page: int = 1, day: str = "",
                       view: str = ""):
        """컬럼인사이트, laid out as GANT's viewer (#/columns): 데일리 (one day's columns, the latest by
        default, then the 5 archive columns before them) or 보관함 (everything newest first, searched
        by meaning (q, by relevance) or by tag, 20 a page)."""
        from life.apps.stocks import gant

        q, page = q.strip()[:160], max(1, min(page, 10_000))
        tag = tag if gant.TAG_KEY.match(tag or "") else ""
        day = day if gant.DAY.match(day or "") else ""
        archive = bool(q or tag or view == "archive" or page > 1)
        daily = found = error = None
        try:
            if archive:
                found = gant.search(q=q, tag=tag, page=page)
            else:
                daily = gant.daily(day)
                # the short archive under the day: what came before the latest day's posts
                found = gant.search(offset=0 if day else len(daily.get("posts") or []), limit=5)
        except gant.GantUnavailable:
            error = GANT_DOWN
        total = int((found or {}).get("total") or 0)
        tag_info = (found or {}).get("tag")
        query = {k: v for k, v in (("view", "archive"), ("q", q), ("tag", tag)) if v}
        here = ("/stocks?" + urllib.parse.urlencode({**query, **({"page": page} if page > 1 else {})})) if archive \
            else ("/stocks?day=" + day if day else "/stocks")
        return _stocks_page(request, "stocks_columns.html", "columns", q=q, tag=tag, page=page, day=day,
                            daily=daily, found=found, error=error, here=here, archive=archive,
                            page_base="/stocks?" + urllib.parse.urlencode({**query, "page": ""}),
                            tag_label=tag_info.get("label") if isinstance(tag_info, dict) else tag,
                            pages=max(1, -(-total // gant.PAGE_SIZE)))

    @app.get("/stocks/columns/{post_id}")
    def stocks_column(post_id: str, request: Request, back: str = "", tab: str = ""):
        """One column as GANT's viewer shows it: GANT 해석, 본문 and 함께 읽기 as tabs."""
        from life.apps.stocks import gant

        back = back if back.startswith("/stocks") and "//" not in back else "/stocks"
        try:
            detail = gant.column(post_id)
        except gant.GantUnavailable:
            return _stocks_page(request, "stocks_columns.html", "columns", q="", tag="", page=1, day="", daily=None,
                                found=None, error=GANT_DOWN, here="/stocks", archive=False, page_base="/stocks?page=",
                                tag_label="", pages=1)
        if detail is None:
            return _error_page(request, 404, "그 컬럼을 찾을 수 없어요.")
        tab = tab if tab in ("body", "related") else "comment"
        comment = detail.get("comment") or {}
        summary = str(comment.get("summary") or "").strip()
        related = [r for r in detail.get("related") or [] if isinstance(r, dict)]
        consulted_ids = set(comment.get("consulted_post_ids") or [])
        groups = gant.related_groups(related + [r for r in detail.get("later_related") or [] if isinstance(r, dict)])
        body_label = ("본문" if detail.get("text") else "보관 요약" if detail.get("summary_ko")
                      else "원문 발췌" if detail.get("preview") else "에이전트 요약" if summary
                      else "수록 정보")
        from_archive = back.startswith("/stocks?") and any(k in back for k in ("view=archive", "q=", "tag=", "page="))

        def column_href(other_id: str, other_tab: str = "comment") -> str:
            """A column's page that goes back to the same list (and opens on the same tab)."""
            return f"/stocks/columns/{other_id}?" + urllib.parse.urlencode(
                {"back": back, **({"tab": other_tab} if other_tab != "comment" else {})})

        return _stocks_page(request, "stocks_column.html", "columns", c=detail, sys_back=back, read_tab=tab,
                            here=f"/stocks/columns/{post_id}", groups=groups, body_label=body_label,
                            back_label="컬럼 보관함" if from_archive
                            else "티커 동향" if back.startswith("/stocks/ticker") else "컬럼 데일리",
                            digest=summary if summary and summary not in (str(comment.get("takeaway") or "").strip(),
                                                                         str(comment.get("watch") or "").strip()) else "",
                            related_count=sum(len(g["posts"]) for g in groups),
                            consulted=[r for r in related if r.get("post_id") in consulted_ids],
                            paragraphs=[p.strip() for p in re.split(r"\n\s*\n", detail.get("text") or "") if p.strip()],
                            column_href=column_href)

    @app.get("/stocks/ticker")
    def stocks_ticker(request: Request, family=Depends(family_db)):
        """티커: a box for a ticker and the member's earlier trends."""
        from life.apps.stocks import trend

        return _stocks_page(request, "stocks_ticker.html", "ticker",
                            trends=trend.list_for(family, member_of(request)["id"]))

    @app.get("/stocks/ticker/{trend_id}")
    def stocks_trend(trend_id: int, request: Request, family=Depends(family_db)):
        from life.apps.stocks import trend

        row = trend.get(family, trend_id)
        if row is None or row["member_id"] != member_of(request)["id"]:
            return _error_page(request, 404, "그 동향을 찾을 수 없어요.")
        return _stocks_page(request, "stocks_trend.html", "ticker", t=row, sys_back="/stocks/ticker")

    # ---- item ----

    @app.get("/items/{item_id}")
    def item_page(item_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        item = policy_repo.get_item(policy, item_id)
        if item is None:
            return _error_page(request, 404, "그 항목을 찾을 수 없어요.")
        body = item.get("body") or {}
        amendments = sorted(body.get("amendments") or [], key=lambda a: a.get("as_of") or "",
                            reverse=True)
        sources = policy_repo.list_item_sources(policy, item_id)
        doc_titles = {s["document_id"]: s["doc_title"] for s in sources}
        evidence = policy_repo.list_evidence(policy, item_id)
        for row in evidence:
            if row["document_id"] not in doc_titles:
                doc = policy_repo.get_document(policy, row["document_id"])
                doc_titles[row["document_id"]] = doc["title"] if doc else ""
            row["doc_title"] = doc_titles[row["document_id"]]
        match = benefit_repo.latest_match_for_item(me, item_id)
        tags = (match or {}).get("tags")
        grade = chips = None
        hidden_kinds: list[str] = []
        grader = _grader(me)
        if grader is not None and tags:
            grade, chips = grader[0](tags), grader[1](tags)
            hidden_kinds = _pipeline_module("classify").hidden_kinds(me)
        return _sys_page(request, "item.html", me, None, sys_back=BENEFITS_APP["url"], item=item, body=body,
                      amendments=amendments, evidence=evidence, sources=sources,
                      versions=policy_repo.list_versions(policy, item_id), match=match,
                      match_stale=_match_is_stale(me, match, item), use=tags,
                      grade=grade, grade_chips=chips or [], hidden_kinds=hidden_kinds,
                      kind_labels=_kind_info()[0], hideable_kinds=_kind_info()[1],
                      state=benefit_repo.get_item_states(me).get(item_id),
                      others=_others_marks(me).get(item_id, []))

    # ---- questions ----

    @app.get("/questions")
    def questions_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        cards = []
        for q in benefit_repo.list_questions(me, status="open"):
            f = fields.FIELD_BY_KEY.get(q["field_key"]) if q["field_key"] else None
            if f is not None and f.derived:
                f = None
            item = policy_repo.get_item(policy, q["item_id"]) if q["item_id"] else None
            cards.append({"q": q, "field": _field_view(f, None) if f else None,
                          "item_title": item["title"] if item else None})
        share = _share_of(me)
        return _sys_page(request, "questions.html", me, "questions", cards=cards, share=share,
                         pending=_pending_count(policy, me) if share["enough"] else 0)

    # ---- profile ----

    @app.get("/profile")
    def profile_page(request: Request, welcome: int = 0, policy=Depends(policy_db), me=Depends(me_db)):
        profile = profile_repo.get_profile(me)
        share = fields.completeness(profile)
        return render(request, "profile.html", tab="settings", groups=_profile_groups(profile),
                      profile_empty=not profile, welcome=bool(welcome), share=share, share_text=share_text(share),
                      least_percent=round(fields.BENEFIT_MIN_SHARE * 100),
                      family_size=len(family_repo.list_members(me)),
                      pending=_pending_count(policy, me) if share["enough"] else 0)

    # ---- apps ----

    @app.get("/apps")
    def apps_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        """The home: widgets over what is coming and the benefits, then every app at the same
        level — 정부 혜택 (built in) first, then the apps the owner made — and the projects that
        ended."""
        return _home_page(request, policy, me)

    def _form(coll: dict, values: dict, *, fill_today: bool) -> list[dict]:
        today = config.today_local().isoformat()
        form = []
        for f in coll["fields"]:
            value = values.get(f["key"])
            if value is None and f["type"] == "date" and fill_today:
                value = today
            form.append({**f, "value": value,
                         "text": "" if value is None or f["type"] == "bool" else
                         (fmt.group_int(value) if f["type"] == "money" else str(value))})
        return form

    @app.get("/apps/{app_id}/benefits")
    def app_benefits(app_id: int, request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        """Benefits related to an app (a project): the matched ones that share its words."""
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _error_page(request, 404, "그 앱을 찾을 수 없어요.")
        return render(request, "app_benefits.html", tab="apps", app=row, spec=row["spec"],
                      rows=_related_benefits(policy, me, row["spec"]), words=project.terms(row["spec"]),
                      profile_empty=not profile_repo.get_profile(me))

    @app.get("/apps/{app_id}")
    def app_page(app_id: int, request: Request, edit: int | None = None, view: str | None = None,
                 policy=Depends(policy_db), me=Depends(me_db)):
        """An app: its own screen in a frame, or the basic screen (records as lists) before it
        has one, when asked (?view=basic) and to edit a record there."""
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _error_page(request, 404, "그 앱을 찾을 수 없어요.")
        spec = row["spec"]
        has_screen = bool(row.get("screen_html"))
        members = family_repo.list_members(me, active_only=False)
        owner_name = next((m["name"] for m in members if m["id"] == row["owner_id"]), "")
        common = {"app": row, "spec": spec, "has_screen": has_screen, "app_mode": True,
                  "fix_say": f"{row['name']} 앱 고쳐줘: ", "finish_say": f"{row['name']} 마무리해줘",
                  "related": len(_related_benefits(policy, me, spec)),
                  "is_owner": row["owner_id"] == member_of(request)["id"], "owner_name": owner_name,
                  "family_size": sum(1 for m in members if m["status"] == "active"),
                  "member_names": {m["id"]: m["name"] for m in members}}
        if has_screen and row["status"] == "active" and view != "basic" and edit is None:
            return render(request, "app_screen.html", tab="apps", sandbox=app_screen.FRAME_SANDBOX, **common)
        today = config.today_local()
        records = app_repo.list_records(me, app_id)
        editing = next((r for r in records if r["id"] == edit), None) if edit is not None else None
        sections = []
        for section in app_views.basic_sections(spec, records):
            coll = app_spec.collection(spec, section["key"])
            if editing is not None and (editing.get("collection") or app_spec.MAIN) == coll["key"]:
                section["form"] = _form(coll, editing.get("values") or {}, fill_today=False)
                section["editing"] = editing
            elif coll["single"]:
                current = section["rows"][0]["values"] if section["rows"] else {}
                section["form"] = _form(coll, current, fill_today=False)
            else:
                section["form"] = _form(coll, {}, fill_today=True)
            section["fed_by"] = coll.get("fed_by") or ""
            sections.append(section)
        return render(request, "app.html", tab="apps", sections=sections, editing=editing, basic=True,
                      links=app_views.link_suggestions(spec, records, profile_repo.get_profile(me), today=today),
                      describe=app_spec.describe(spec), count=len(records), **common)

    def _frame_response(request: Request, spec: dict, screen: str, *, preview: bool) -> Response:
        html = app_screen.compose(spec, screen, today=config.today_local().isoformat(), preview=preview,
                                  theme=theme_of(request))
        # no-transform: Cloudflare otherwise adds its bot-detection script to HTML pages. In the
        # sandboxed frame that script fails (it reads a hidden iframe's document, which the sandbox
        # makes cross-origin) and the frame reports its error as the screen's own.
        return Response(html, media_type="text/html; charset=utf-8", headers={
            "Content-Security-Policy": app_screen.FRAME_CSP, "Cache-Control": "no-store, no-transform",
            "X-DNS-Prefetch-Control": "off"})

    @app.get("/apps/{app_id}/frame")
    def app_frame(app_id: int, request: Request, me=Depends(me_db)):
        row = app_repo.get_app(me, app_id)
        if row is None or not row.get("screen_html"):
            return _error_page(request, 404, "그 앱의 화면을 찾을 수 없어요.")
        return _frame_response(request, row["spec"], row["screen_html"], preview=False)

    @app.post("/api/chat/{turn_id}/plan/build")
    def chat_plan_build(turn_id: int, me=Depends(me_db)):
        """만들기 on a 기획서 card: a new turn that makes the app the plan describes."""
        turn = chat_repo.get_chat_turn(me, turn_id)
        if turn is None or not ((turn.get("reply") or {}).get("build_plan")):
            return _json_error(404, "그 기획서를 찾을 수 없어요.")
        if me.execute("SELECT 1 FROM chat_turns WHERE plan_turn=?", (turn_id,)).fetchone():
            return _bad_request("이 기획서로는 이미 만들기 시작했어요.")
        new_id = chat_repo.create_chat_turn(me, _pipeline_module("chat").PLAN_CONFIRM, plan_turn=turn_id)
        return {"ok": True, "turn_id": new_id}

    @app.post("/api/chat/{turn_id}/call/{func}")
    def chat_preview_call(request: Request, turn_id: int, func: str, payload: Any = Body(default=None),
                          me=Depends(me_db)):
        """life.call in a build preview: a test run of the proposed code (records in memory, no pushes)."""
        turn = chat_repo.get_chat_turn(me, turn_id)
        build = ((turn or {}).get("reply") or {}).get("build") or {}
        if not build.get("code"):
            return _json_error(404, "미리 돌려 볼 앱 코드가 없어요.")
        args = (_as_dict(payload) or {}).get("args") or {}
        result = app_runner.run({"name": build["spec"]["name"], "spec": build["spec"]}, func,
                                member_id=member_of(request)["id"], args=args if isinstance(args, dict) else {},
                                test=True, code=build["code"], seed=build.get("seed"))
        if not result.get("ok"):
            return _json_error(500, result.get("error") or "기능을 실행하지 못했어요.")
        return {"ok": True, "result": result.get("result")}

    @app.get("/chat/{turn_id}/frame")
    def chat_frame(turn_id: int, request: Request, me=Depends(me_db)):
        turn = chat_repo.get_chat_turn(me, turn_id)
        build = ((turn or {}).get("reply") or {}).get("build") or {}
        if not build.get("screen"):
            return _error_page(request, 404, "미리 볼 화면이 없어요.")
        return _frame_response(request, build["spec"], build["screen"], preview=True)

    # ---- wallet ----

    @app.get("/wallet")
    def wallet_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        cards = _wallet_cards(policy, me)
        return _sys_page(request, "wallet.html", me, "wallet", cards=cards, groups=_wallet_groups(cards),
                      notice_days=config.settings().wallet_notice_days)

    # ---- ask ----

    @app.get("/ask")
    def ask_page(request: Request, item: int | None = None, policy=Depends(policy_db),
                 me=Depends(me_db)):
        asks = chat_repo.list_asks(me, limit=30)
        titles: dict[int, str] = {}
        for ask in asks:
            iid = ask.get("item_id")
            if iid and iid not in titles:
                row = policy_repo.get_item(policy, iid)
                titles[iid] = row["title"] if row else ""
        focus = policy_repo.get_item(policy, item) if item else None
        return _sys_page(request, "ask.html", me, "ask", asks=asks, titles=titles, focus=focus)

    # ---- filtered ----

    @app.get("/filtered")
    def filtered_page(request: Request, policy=Depends(policy_db), me=Depends(me_db)):
        """비해당 by category (folded), then what the briefing leaves out although it applies:
        not settled yet, or the application period is over."""
        today = config.today_local().isoformat()

        def current(match):
            item = policy_repo.get_item(policy, match["item_id"])
            if item is None or item["status"] not in policy_repo.CURRENT_STATUSES \
                    or match["item_version"] != item["current_version"]:
                return None
            return item

        rows = []
        for match in reversed(benefit_repo.list_matches(me, verdicts=["비해당"])):
            item = current(match)
            if item is not None:
                rows.append({"item": item, "match": match})
        groups = arrange.group_by_category(rows, lambda r: arrange.category_of(r["item"]))
        for g in groups:
            g["more"] = max(0, len(g["rows"]) - FILTERED_PER_CATEGORY)
            g["rows"] = g["rows"][:FILTERED_PER_CATEGORY]
        left_out: dict[str, list[dict]] = {r: [] for r in arrange.LEFT_OUT_REASONS}
        seen: set[int] = set()
        for match in benefit_repo.list_matches(me, verdicts=["해당", "불확실"]):
            item = current(match)
            reason = arrange.left_out_reason(item, today)
            if reason and item["id"] not in seen:
                seen.add(item["id"])
                periods = [a["due_text"] for a in (item["body"].get("actions") or []) if a.get("due_text")]
                left_out[reason].append({"item": item, "match": match, "period": ", ".join(periods)})
        return _sys_page(request, "filtered.html", me, "filtered", groups=groups, total=len(rows),
                      left_out=[{"reason": k, "rows": v} for k, v in left_out.items() if v])

    # ---- settings ----

    @app.get("/settings")
    def settings_page(request: Request, me=Depends(me_db)):
        runs = runs_repo.list_runs(me, limit=10)
        for run in runs:
            run["status_label"] = RUN_STATUS_LABELS.get(run["status"], run["status"])
            run["job_label"] = JOB_LABELS.get(run["job"], run["job"])
            run["stats_text"] = json.dumps(run.get("stats") or {}, ensure_ascii=False, indent=2)
        labels, _ = _kind_info()
        try:
            hidden = _pipeline_module("classify").hidden_kinds(me)
        except PipelineUnavailable:
            hidden = []
        profile = profile_repo.get_profile(me)
        groups = _profile_groups(profile)
        try:
            nudge = _pipeline_module("nudge")
            assistant = {"level": nudge.level_of(me), "levels": list(nudge.LEVEL_LABELS.items()),
                         "kinds": nudge.kinds_of(me), "kind_choices": list(nudge.KIND_LABELS.items()),
                         "cap": nudge.weekly_cap(me, config.today_local())}
        except PipelineUnavailable:
            assistant = None
        return render(request, "settings.html", tab="settings", runs=runs, assistant=assistant,
                      home_screen=kv.get(me, KV_HOME) or HOME_CHOICES[0],
                      family=_family_view(me, member_of(request)), share=fields.completeness(profile),
                      model_usage=_model_usage_view() if member_of(request)["is_admin"] else None,                      least_percent=round(fields.BENEFIT_MIN_SHARE * 100),
                      profile_filled=sum(g["filled"] for g in groups), profile_total=sum(g["total"] for g in groups),
                      subscriptions=len(push.list_subscriptions(me)),
                      running=runs_repo.has_running_run(me, "daily"),
                      hidden_kinds=[(k, labels.get(k, k)) for k in hidden],
                      archived_apps=app_repo.list_apps(me, status="archived"),
                      deleted_apps=[{**a, "count": len(app_repo.list_records(me, a["id"])),
                                     "is_owner": a["owner_id"] == member_of(request)["id"]}
                                    for a in app_repo.list_apps(me, status=None, deleted=True)])

    @app.get("/settings/ui")
    def ui_gallery(request: Request):
        """UI 모음: every part of life-ui (life's pages and the app screens share it), in both themes."""
        return render(request, "ui.html", tab="settings", colors=list(app_spec.COLORS))


# --- JSON API -----------------------------------------------------------------------------------------

_run_lock = threading.Lock()
_run_thread: threading.Thread | None = None


def _as_dict(payload: Any) -> dict | None:
    return payload if isinstance(payload, dict) else None


def _bad_request(message: str = "요청 내용을 확인해 주세요.") -> JSONResponse:
    return _json_error(400, message)


def _register_api(app: FastAPI) -> None:
    @app.post("/api/items/{item_id}/state")
    def item_state(item_id: int, payload: Any = Body(default=None), policy=Depends(policy_db),
                   me=Depends(me_db)):
        data = _as_dict(payload)
        if data is None or "state" not in data:
            return _bad_request()
        state = data["state"]
        if state is not None and state not in STATE_VALUES:
            return _bad_request("알 수 없는 상태예요.")
        if policy_repo.get_item(policy, item_id) is None:
            return _json_error(404, "그 항목을 찾을 수 없어요.")
        snooze_until = until = None
        if state == "later":
            days = data.get("snooze_days", DEFAULT_SNOOZE_DAYS)
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
                return _bad_request("미룰 날수는 1일에서 365일 사이여야 해요.")
            snooze_until = (config.today_local() + timedelta(days=days)).isoformat()
        elif state == "done" and data.get("again_days") is not None:
            days = data["again_days"]
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_AGAIN_DAYS:
                return _bad_request(f"다시 보일 날수는 1일에서 {MAX_AGAIN_DAYS}일 사이여야 해요.")
            until = (config.today_local() + timedelta(days=days)).isoformat()
        elif state == "using":
            if "until" in data:
                raw = data["until"]
                if raw is not None and not isinstance(raw, str):
                    return _bad_request("끝나는 날을 확인해 주세요.")
                until = _normalize_until(raw) if raw else None
                if raw and until is None:
                    return _bad_request("끝나는 날은 2027-03-31이나 2027-03처럼 적어 주세요.")
            else:
                match = benefit_repo.latest_match_for_item(me, item_id)
                until = ((match or {}).get("tags") or {}).get("until")
        benefit_repo.set_item_state(me, item_id, state, snooze_until=snooze_until, until_day=until)
        return {"ok": True, "snooze_until": snooze_until, "until": until}

    @app.post("/api/prefs/home")
    def home_choice(payload: Any = Body(default=None), me=Depends(me_db)):
        """What / opens: the home (apps) or the briefing."""
        data = _as_dict(payload)
        if data is None or data.get("value") not in HOME_CHOICES:
            return _bad_request("첫 화면은 홈이나 브리핑 중에서 골라 주세요.")
        kv.set(me, KV_HOME, data["value"])
        return {"ok": True, "value": data["value"]}

    @app.post("/api/coming/seen")
    def coming_seen(payload: Any = Body(default=None), me=Depends(me_db)):
        """다가오는 일 → 확인: hide that row (until its date changes). {key, date, undo?}"""
        data = _as_dict(payload)
        key = (data or {}).get("key")
        day = (data or {}).get("date")
        if not isinstance(key, str) or not key or len(key) > 80 or not isinstance(day, str):
            return _bad_request("어떤 일인지 알 수 없어요.")
        try:
            date.fromisoformat(day)
        except ValueError:
            return _bad_request("날짜가 맞지 않아요.")
        seen = _coming_seen(me, config.today_local())
        if data.get("undo"):
            seen.pop(key, None)
        else:
            seen[key] = day
        kv.set(me, KV_COMING_SEEN, json.dumps(seen, ensure_ascii=False))
        return {"ok": True}

    @app.post("/api/prefs/app-order")
    def app_order(payload: Any = Body(default=None), me=Depends(me_db)):
        """The home's app icons in the order the member dragged them to. {order: [keys]}"""
        order = (_as_dict(payload) or {}).get("order")
        if (not isinstance(order, list) or len(order) > 200
                or not all(isinstance(k, str) and re.fullmatch(r"[a-z]+\d*", k) for k in order)):
            return _bad_request("앱 순서를 알 수 없어요.")
        kv.set(me, KV_APP_ORDER, json.dumps(list(dict.fromkeys(order))))
        return {"ok": True}

    # ---- 먼저 말 거는 비서 (life/assistant/suggest/nudge.py) ----

    @app.post("/api/prefs/nudge")
    def nudge_prefs(payload: Any = Body(default=None), me=Depends(me_db)):
        """{level?: off|sometimes|normal|often, kinds?: [kind], nudge_id?: the intro answered}"""
        nudge = _pipeline_module("nudge")
        data = _as_dict(payload) or {}
        level, kinds, nudge_id = data.get("level"), data.get("kinds"), data.get("nudge_id")
        if level is None and kinds is None:
            return _bad_request("바꿀 것이 없어요.")
        try:
            if isinstance(nudge_id, int) and not isinstance(nudge_id, bool) and level is not None:
                nudge.answer_intro(me, nudge_id, level)
                level = None
            nudge.set_prefs(me, level=level, kinds=kinds)
        except ValueError:
            return _bad_request("비서 설정을 알 수 없어요.")
        return {"ok": True, "level": nudge.level_of(me), "kinds": nudge.kinds_of(me)}

    @app.post("/api/nudges/items/{item_id}/react")
    def nudge_react(item_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        """해 줘 (acted), 좋아요 (liked) or 관심 없어요 (dismissed) on one item."""
        nudge = _pipeline_module("nudge")
        reaction = (_as_dict(payload) or {}).get("reaction")
        if reaction not in nudge.REACTIONS:
            return _bad_request("반응을 알 수 없어요.")
        done = nudge.react(me, item_id, reaction)
        if done is None:
            return _json_error(404, "찾지 못했어요.")
        return {"ok": True, "reaction": reaction}

    @app.post("/api/nudges/{nudge_id}/less")
    def nudge_less(nudge_id: int, me=Depends(me_db)):
        """덜 자주: one step fewer messages."""
        nudge = _pipeline_module("nudge")
        if nudge.get_nudge(me, nudge_id) is None:
            return _json_error(404, "찾지 못했어요.")
        return {"ok": True, **nudge.less_often(me, nudge_id)}

    @app.post("/api/prefs/theme")
    def theme_choice(payload: Any = Body(default=None), me=Depends(me_db)):
        """화면 테마: follow the phone (system), light or dark. App screens follow it too."""
        data = _as_dict(payload)
        if data is None or data.get("value") not in THEME_CHOICES:
            return _bad_request("화면 테마는 시스템, 밝게, 어둡게 중에서 골라 주세요.")
        kv.set(me, KV_THEME, data["value"])
        return {"ok": True, "value": data["value"]}

    # ---- family ----

    def _not_admin(request: Request) -> JSONResponse | None:
        if not member_of(request)["is_admin"]:
            return _json_error(403, "관리자만 할 수 있어요.")
        return None

    # ---- 주식칼럼 ----

    @app.post("/api/stocks/trends")
    def stocks_trend_new(request: Request, payload: Any = Body(default=None), family=Depends(family_db)):
        """A ticker or a name to look into: queued for the trend worker (life/apps/stocks/trend.py)."""
        from life.apps.stocks import trend

        data = _as_dict(payload) or {}
        raw, code, name = data.get("query"), data.get("code"), data.get("name")
        query = " ".join(raw.split()) if isinstance(raw, str) else ""
        if not query or len(query) > trend.MAX_QUERY or not query.isprintable():
            return _bad_request(f"티커나 회사 이름을 {trend.MAX_QUERY}자 안으로 적어 주세요.")
        # a stock picked from the suggestions: its code is what is looked up, its name is shown
        picked = isinstance(code, str) and trend.CODE.match(code.strip() or "-")
        name = " ".join(name.split())[:trend.MAX_QUERY] if picked and isinstance(name, str) else ""
        if name and not name.isprintable():
            name = ""
        member_id = member_of(request)["id"]
        waiting = [t for t in trend.list_for(family, member_id, limit=10) if t["status"] in ("queued", "running")]
        if len(waiting) >= 3:
            return _json_error(429, "찾는 중인 종목이 3개 있어요. 하나가 끝나면 다시 찾아 주세요.")
        trend_id = trend.create(family, member_id, code.strip() if picked else query, name or None)
        return {"ok": True, "id": trend_id, "url": f"/stocks/ticker/{trend_id}"}

    @app.get("/api/stocks/suggest")
    def stocks_suggest(request: Request, q: str = ""):
        """Stocks for the ticker box as the member types (Naver's autocomplete through the server)."""
        from life.apps.stocks import trend

        q = " ".join(q.split())[:trend.MAX_QUERY]
        if not q:
            return {"items": []}
        try:
            return {"items": trend.suggest(q)}
        except Exception as exc:  # noqa: BLE001 - the box still takes what is typed
            log.info("stocks: suggest failed: %s", exc)
            return {"items": [], "error": "추천 종목을 불러오지 못했어요."}

    @app.get("/api/stocks/trends/{trend_id}")
    def stocks_trend_state(trend_id: int, request: Request, family=Depends(family_db)):
        from life.apps.stocks import trend

        row = trend.get(family, trend_id)
        if row is None or row["member_id"] != member_of(request)["id"]:
            return _json_error(404, "그 동향을 찾을 수 없어요.")
        return {"status": row["status"], "progress": row["progress"], "error": row["error"]}

    @app.post("/api/stocks/trends/{trend_id}/delete")
    def stocks_trend_delete(trend_id: int, request: Request, family=Depends(family_db)):
        """찾아본 종목 지우기: the member's own trend, whatever its state (a running one stops)."""
        from life.apps.stocks import trend

        if not trend.delete(family, member_of(request)["id"], trend_id):
            return _json_error(404, "그 동향을 찾을 수 없어요.")
        return {"ok": True}

    @app.post("/api/family/invites")
    def family_invite(request: Request, payload: Any = Body(default=None), family=Depends(family_db)):
        """A one-time link for a new member (only its hash is kept: the link is shown once)."""
        denied = _not_admin(request)
        if denied:
            return denied
        data = _as_dict(payload) or {}
        try:
            token = family_repo.create_invite(family, data.get("name"), created_by=member_of(request)["id"])
        except ValueError as exc:
            return _bad_request(str(exc))
        return {"ok": True, "url": _invite_url(request, token), "days": family_repo.INVITE_DAYS}

    @app.post("/api/family/invites/{invite_id}/cancel")
    def family_invite_cancel(invite_id: int, request: Request, family=Depends(family_db)):
        denied = _not_admin(request)
        if denied:
            return denied
        family_repo.cancel_invite(family, invite_id)
        return {"ok": True}

    @app.post("/api/family/members/{member_id}/remove")
    def family_remove(member_id: int, request: Request, family=Depends(family_db)):
        denied = _not_admin(request)
        if denied:
            return denied
        target = family_repo.get_member(family, member_id)
        if target is None or target["status"] != "active":
            return _json_error(404, "그 구성원을 찾을 수 없어요.")
        if member_id == member_of(request)["id"]:
            return _bad_request("자기 자신은 뺄 수 없어요.")
        try:
            family_repo.remove_member(family, member_id)
        except ValueError as exc:
            return _bad_request(str(exc))
        log.info("member %s removed by %s", member_id, member_of(request)["id"])
        return {"ok": True}

    @app.post("/api/family/me/name")
    def family_rename(request: Request, payload: Any = Body(default=None), family=Depends(family_db)):
        data = _as_dict(payload) or {}
        try:
            family_repo.rename_member(family, member_of(request)["id"], data.get("name"))
        except ValueError as exc:
            return _bad_request(str(exc))
        return {"ok": True, "name": family_repo.get_member(family, member_of(request)["id"])["name"]}

    @app.post("/api/family/me/password")
    def family_password(request: Request, payload: Any = Body(default=None), family=Depends(family_db)):
        """A new password for the member who is logged in. Their other devices log out; this one
        gets a new cookie."""
        data = _as_dict(payload) or {}
        current, new = data.get("current"), data.get("password")
        if not isinstance(current, str) or not isinstance(new, str):
            return _bad_request()
        member_id = member_of(request)["id"]
        address = auth.client_address(request)
        if auth.is_locked_out(address):
            return _json_error(429, "여러 번 틀렸어요. 15분 뒤에 다시 시도하세요.")
        if not auth.check_password(family, current, member_id):
            auth.record_failure(address)
            return _bad_request("지금 비밀번호가 맞지 않아요.")
        try:
            auth.set_password(family, new, member_id)
        except ValueError as exc:
            return _bad_request(str(exc))
        response = JSONResponse({"ok": True})
        auth.set_session_cookie(response, request, family_repo.get_member(family, member_id))
        return response

    @app.post("/api/kinds/{kind}")
    def kind_hidden(kind: str, payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        if data is None or not isinstance(data.get("hidden"), bool):
            return _bad_request()
        try:
            classify = _pipeline_module("classify")
        except PipelineUnavailable:
            return _json_error(503, "지금은 바꿀 수 없어요.")
        if kind not in classify.HIDEABLE_KINDS:
            return _bad_request("접을 수 없는 종류예요.")
        return {"ok": True, "hidden": classify.set_kind_hidden(me, kind, data["hidden"])}

    @app.post("/api/questions/{question_id}/answer")
    def question_answer(question_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        if data is None or "value" not in data:
            return _bad_request()
        question = benefit_repo.get_question(me, question_id)
        if question is None:
            return _json_error(404, "그 질문을 찾을 수 없어요.")
        if question["status"] != "open":
            return _json_error(409, "이미 처리한 질문이에요.")
        value = data["value"]
        key = question["field_key"]
        if key is not None:
            if key not in fields.FIELD_BY_KEY:
                return _bad_request("이 질문은 지금 답할 수 없어요. 건너뛰기를 눌러 주세요.")
            try:
                value = fields.validate_value(key, value)
            except ValueError as exc:
                return _bad_request(str(exc))
            if value is None:
                return _bad_request("값을 입력해 주세요. 모르면 건너뛰기를 누르세요.")
        else:
            if not isinstance(value, str) or not value.strip():
                return _bad_request("답을 입력해 주세요.")
            value = value.strip()
            if len(value) > MAX_QUESTION_CHARS:
                return _bad_request(f"{MAX_QUESTION_CHARS}자 이내로 입력해 주세요.")
        benefit_repo.answer_question(me, question_id, value)
        return {"ok": True, "profile_hash": profile_repo.profile_hash(me)}

    @app.post("/api/questions/{question_id}/dismiss")
    def question_dismiss(question_id: int, me=Depends(me_db)):
        question = benefit_repo.get_question(me, question_id)
        if question is None:
            return _json_error(404, "그 질문을 찾을 수 없어요.")
        benefit_repo.dismiss_question(me, question_id)
        return {"ok": True}

    @app.put("/api/profile")
    def profile_save(payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        values = _as_dict(data.get("values")) if data else None
        if values is None:
            return _bad_request()
        clean: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for key, raw in values.items():
            if key not in fields.FIELD_BY_KEY:
                errors[key] = "알 수 없는 항목이에요."
                continue
            try:
                clean[key] = fields.validate_value(key, raw)
            except ValueError as exc:
                errors[key] = str(exc)
        if errors:
            return JSONResponse({"ok": False, "error": "입력한 값을 확인해 주세요.",
                                 "errors": errors, "profile_hash": profile_repo.profile_hash(me)},
                                status_code=400)
        new_hash = profile_repo.set_profile_values(me, clean) if clean else profile_repo.profile_hash(me)
        share = fields.completeness(profile_repo.get_profile(me))
        return {"ok": True, "profile_hash": new_hash, "errors": {}, "saved": clean,
                "share": {"percent": share["percent"], "enough": share["enough"], "text": share_text(share)}}

    @app.post("/api/ask")
    def ask_create(request: Request, payload: Any = Body(default=None), policy=Depends(policy_db)):
        data = _as_dict(payload)
        if data is None:
            return _bad_request()
        question = data.get("question")
        if not isinstance(question, str) or not question.strip():
            return _bad_request("질문을 입력해 주세요.")
        question = question.strip()
        if len(question) > MAX_QUESTION_CHARS:
            return _bad_request(f"질문은 {MAX_QUESTION_CHARS}자 이내로 적어 주세요.")
        item_id = data.get("item_id")
        if item_id is not None:
            if isinstance(item_id, bool) or not isinstance(item_id, int):
                return _bad_request()
            if policy_repo.get_item(policy, item_id) is None:
                return _json_error(404, "그 항목을 찾을 수 없어요.")
        try:
            ask_id = _submit_question(question, item_id, member_of(request)["id"])
        except Exception as exc:  # noqa: BLE001
            log.warning("submit_question failed: %s", exc)
            return _json_error(503, "질문 기능을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
        return {"id": ask_id}

    @app.get("/api/ask/{ask_id}")
    def ask_get(ask_id: int, me=Depends(me_db)):
        ask = chat_repo.get_ask(me, ask_id)
        if ask is None:
            return _json_error(404, "그 질문을 찾을 수 없어요.")
        return ask

    # ---- chat ----

    @app.post("/api/chat")
    def chat_create(request: Request, payload: Any = Body(default=None)):
        data = _as_dict(payload)
        message = data.get("message") if data else None
        if not isinstance(message, str) or not message.strip():
            return _bad_request("하고 싶은 말을 적어 주세요.")
        message = message.strip()
        if len(message) > MAX_QUESTION_CHARS:
            return _bad_request(f"{MAX_QUESTION_CHARS}자 이내로 적어 주세요.")
        now = data.get("now", False)  # 지금 보내기: answered without waiting for the turns before it
        if not isinstance(now, bool):
            return _bad_request()
        try:
            turn_id = _submit_chat(message, member_of(request)["id"], now)
        except Exception as exc:  # noqa: BLE001
            log.warning("submit chat failed: %s", exc)
            return _json_error(503, "채팅을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
        return {"id": turn_id}

    @app.post("/api/chat/files")
    async def chat_create_with_files(request: Request):
        """A message with photos or documents (multipart: `message`, `files`). The files are
        checked and read before the turn is queued; a refused one leaves nothing behind."""
        try:
            attach = _pipeline_module("attach")
        except PipelineUnavailable:
            return _json_error(503, "채팅을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            length = 0
        if length > attach.MAX_TOTAL_BYTES + 1024 * 1024:
            return _json_error(413, f"한 번에 올리는 파일은 모두 합쳐 {attach.MAX_TOTAL_BYTES // 1024 // 1024}MB까지예요.")
        try:
            form = await request.form(max_files=attach.MAX_FILES + 1, max_fields=10)
        except Exception:  # noqa: BLE001 - a broken or too large form
            return _bad_request("파일을 받지 못했어요. 다시 올려 주세요.")
        try:
            message = form.get("message")
            message = message.strip() if isinstance(message, str) else ""
            now = form.get("now") == "1"
            uploads = [f for f in form.getlist("files") if hasattr(f, "read")]
            if len(message) > MAX_QUESTION_CHARS:
                return _bad_request(f"{MAX_QUESTION_CHARS}자 이내로 적어 주세요.")
            if not uploads:
                return _bad_request("올릴 파일을 골라 주세요.")
            files = [(f.filename, await f.read()) for f in uploads]
        finally:
            await form.close()
        member_id = member_of(request)["id"]
        try:
            saved = await run_in_threadpool(attach.save, member_id, files)
        except attach.AttachmentError as exc:
            return _bad_request(str(exc))
        try:
            turn_id = await run_in_threadpool(_pipeline_module("chat").submit_message, message, member_id, saved,
                                              skip_wait=now)
        except Exception as exc:  # noqa: BLE001
            log.warning("submit chat with files failed: %s", exc)
            return _json_error(503, "채팅을 지금 쓸 수 없어요. 잠시 뒤에 다시 시도하세요.")
        return {"id": turn_id, "files": len(saved)}

    @app.get("/api/chat/{turn_id}/files/{n}")
    def chat_file(turn_id: int, n: int, me=Depends(me_db)):
        """A file sent with one of the member's own turns. Photos and PDFs open in the browser,
        other documents download."""
        turn = chat_repo.get_chat_turn(me, turn_id)
        found = next((a for a in (turn or {}).get("attachments") or [] if a.get("n") == n), None)
        if found is None:
            return _json_error(404, "그 파일을 찾을 수 없어요.")
        try:
            attach = _pipeline_module("attach")
        except PipelineUnavailable:
            return _json_error(503, "파일을 지금 볼 수 없어요.")
        path = attach.path_of(found)
        if path is None:
            return _json_error(404, f"보관 기간({attach.KEEP_DAYS}일)이 지나 지운 파일이에요.")
        inline = found.get("kind") == "image" or found.get("format") == "pdf"
        quoted = urllib.parse.quote(found.get("name") or "file")
        return FileResponse(path, media_type=attach.mime_of(found), headers={
            "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quoted}",
            "Cache-Control": "private, max-age=86400"})

    @app.get("/api/chat/{turn_id}")
    def chat_get(turn_id: int, me=Depends(me_db)):
        turn = chat_repo.get_chat_turn(me, turn_id)
        if turn is None:
            return _json_error(404, "그 대화를 찾을 수 없어요.")
        try:
            turn["stage"] = _pipeline_module("chat").build_stage(turn)
        except PipelineUnavailable:
            turn["stage"] = None
        return turn

    @app.post("/api/chat/{turn_id}/stop")
    def chat_stop(turn_id: int, me=Depends(me_db)):
        """멈추기: a waiting or running turn ends now; the model call it is in is cut off."""
        try:
            chat = _pipeline_module("chat")
        except PipelineUnavailable:
            return _json_error(503, "지금은 멈출 수 없어요.")
        if not chat.stop_turn(me, turn_id):
            turn = chat_repo.get_chat_turn(me, turn_id)
            if turn is None:
                return _json_error(404, "그 대화를 찾을 수 없어요.")
            return _json_error(409, "이미 답이 끝난 대화예요.")
        return {"ok": True}

    @app.post("/api/chat/{turn_id}/discard")
    def chat_discard(turn_id: int, me=Depends(me_db)):
        """만들기 취소: the app a turn proposed, and its preview, are dropped."""
        try:
            chat = _pipeline_module("chat")
        except PipelineUnavailable:
            return _json_error(503, "지금은 취소할 수 없어요.")
        try:
            dropped = chat.discard_build(me, turn_id)
        except KeyError:
            return _json_error(404, "그 대화를 찾을 수 없어요.")
        except chat.ChatStateError as exc:
            return _json_error(409, str(exc))
        return {"ok": True, "discarded": dropped}

    @app.post("/api/chat/{turn_id}/apply")
    def chat_apply(turn_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        if data is None:
            return _bad_request()
        keys, questions, records = data.get("fields", []), data.get("questions", []), data.get("records", [])
        build, seed, finish = data.get("build", False), data.get("seed", True), data.get("finish", False)
        shared = data.get("shared")
        if (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
                or not isinstance(questions, list) or not isinstance(records, list)
                or any(isinstance(q, bool) or not isinstance(q, int) for q in questions)
                or any(isinstance(r, bool) or not isinstance(r, int) for r in records)
                or not isinstance(build, bool) or not isinstance(seed, bool) or not isinstance(finish, bool)
                or not (shared is None or isinstance(shared, bool))):
            return _bad_request()
        try:
            chat = _pipeline_module("chat")
        except PipelineUnavailable:
            return _json_error(503, "지금은 적용할 수 없어요.")
        try:
            result = chat.apply_turn(me, turn_id, field_keys=keys, question_ids=questions,
                                     record_indexes=records, build=build, seed=seed, finish=finish,
                                     shared=shared)
        except KeyError:
            return _json_error(404, "그 대화를 찾을 수 없어요.")
        except chat.ChatStateError as exc:
            return _json_error(409, str(exc))
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"ok": True, **result}

    @app.post("/api/chat/{turn_id}/check")
    def chat_check(turn_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        """Values checked against a proposed app's spec, for its preview (nothing is stored)."""
        turn = chat_repo.get_chat_turn(me, turn_id)
        build = ((turn or {}).get("reply") or {}).get("build")
        if not build:
            return _json_error(404, "그 미리보기를 찾을 수 없어요.")
        data = _as_dict(payload)
        values = _record_values(payload)
        if values is None:
            return _bad_request()
        try:
            clean = app_spec.clean_record(build["spec"], data.get("collection"), values)
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"values": clean}

    # ---- apps ----

    def _active_app(me, app_id: int):
        row = app_repo.get_app(me, app_id)
        return row if row is not None and row["status"] == "active" else None

    def _record_values(payload: Any):
        data = _as_dict(payload)
        values = _as_dict(data.get("values")) if data else None
        return values

    def _first_collection(spec: dict) -> str:
        return spec["collections"][0]["key"]

    # ---- an app's server code: actions, jobs, accounts (docs/APP_CONTAINER.md 4) ----

    @app.post("/api/apps/{app_id}/call/{func}")
    def app_call(request: Request, app_id: int, func: str, payload: Any = Body(default=None), me=Depends(me_db)):
        """life.call(func, args) from the app's screen: one of the spec's actions, run now for the member."""
        row = _active_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        if not any(a["key"] == func for a in row["spec"].get("actions") or []):
            return _bad_request("이 앱에 그런 기능은 없어요.")
        args = (_as_dict(payload) or {}).get("args") or {}
        if not isinstance(args, dict):
            return _bad_request("기능에 넘길 값이 올바르지 않아요.")
        result = app_runner.run(row, func, member_id=member_of(request)["id"], args=args)
        if not result.get("ok"):
            return _json_error(500, result.get("error") or "기능을 실행하지 못했어요.")
        return {"ok": True, "result": result.get("result")}

    @app.get("/api/apps/{app_id}/jobs")
    def app_jobs_list(app_id: int, me=Depends(me_db)):
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        return {"jobs": app_jobs.jobs_view(row), "has_code": app_code.read_code(app_id) is not None}

    @app.post("/api/apps/{app_id}/jobs/{job_key}/run")
    def app_job_run(request: Request, app_id: int, job_key: str, me=Depends(me_db)):
        """지금 실행 (also restarts a job that stopped after three failures, when it succeeds)."""
        row = _active_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        if not any(j["key"] == job_key for j in row["spec"].get("jobs") or []):
            return _bad_request("이 앱에 그런 자동 작업은 없어요.")
        result = app_jobs.run_job(row, job_key, member_of(request)["id"], manual=True)
        return {"ok": bool(result.get("ok")), "error": result.get("error"), "result": result.get("result"),
                "logs": (result.get("logs") or [])[-20:]}

    @app.get("/api/apps/{app_id}/accounts")
    def app_accounts(request: Request, app_id: int, me=Depends(me_db)):
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        return {"accounts": app_code.accounts_view(member_of(request)["id"], row)}

    @app.post("/api/apps/{app_id}/accounts/{key}")
    def app_account_set(request: Request, app_id: int, key: str, payload: Any = Body(default=None),
                        me=Depends(me_db)):
        """The member's own values for one account of the app (kept under secrets; never shown again)."""
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        account = next((a for a in row["spec"].get("accounts") or [] if a["key"] == key), None)
        if account is None:
            return _bad_request("이 앱에 그런 계정은 없어요.")
        try:
            app_code.write_account(member_of(request)["id"], app_id, account, (_as_dict(payload) or {}).get("values"))
        except ValueError as exc:
            return _bad_request(str(exc))
        return {"ok": True}

    @app.post("/api/apps/{app_id}/accounts/{key}/delete")
    def app_account_delete(request: Request, app_id: int, key: str, me=Depends(me_db)):
        row = app_repo.get_app(me, app_id)
        if row is None or not any(a["key"] == key for a in row["spec"].get("accounts") or []):
            return _json_error(404, "그 계정을 찾을 수 없어요.")
        app_code.delete_account(member_of(request)["id"], app_id, key)
        return {"ok": True}

    @app.get("/api/apps/{app_id}/records")
    def record_list(app_id: int, collection: str | None = None, me=Depends(me_db)):
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        try:
            key = app_spec.collection(row["spec"], collection or _first_collection(row["spec"]))["key"]
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"records": [app_store.record_view(r) for r in app_repo.list_records(me, app_id, key)]}

    @app.post("/api/apps/{app_id}/records")
    def record_add(app_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        row = _active_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        data = _as_dict(payload)
        values = _record_values(payload)
        if values is None:
            return _bad_request()
        try:
            record = app_store.add(me, row, data.get("collection") or _first_collection(row["spec"]), values)
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"ok": True, "id": record["id"], "record": record}

    @app.post("/api/apps/{app_id}/records/{record_id}")
    def record_update(app_id: int, record_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        """Change a record: all its values, or with "merge": true only the given ones (null empties)."""
        row = _active_app(me, app_id)
        record = app_repo.get_record(me, record_id)
        if row is None or record is None or record["app_id"] != app_id:
            return _json_error(404, "그 기록을 찾을 수 없어요.")
        data = _as_dict(payload)
        values = _record_values(payload)
        if values is None or not isinstance(data.get("merge", False), bool):
            return _bad_request()
        try:
            saved = app_store.update(me, row, record, values, merge=data.get("merge", False))
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"ok": True, "record": saved}

    @app.get("/api/apps/{app_id}/single/{collection}")
    def single_get(app_id: int, collection: str, me=Depends(me_db)):
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        try:
            current = app_store.get_single(me, row, collection)
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"values": (current or {}).get("values") or {}, "id": (current or {}).get("id")}

    @app.post("/api/apps/{app_id}/single/{collection}")
    def single_set(app_id: int, collection: str, payload: Any = Body(default=None), me=Depends(me_db)):
        row = _active_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        values = _record_values(payload)
        if values is None:
            return _bad_request()
        try:
            record = app_store.set_single(me, row, collection, values)
        except app_spec.SpecError as exc:
            return _bad_request(str(exc))
        return {"ok": True, "record": record}

    @app.post("/api/apps/{app_id}/records/{record_id}/delete")
    def record_delete(app_id: int, record_id: int, me=Depends(me_db)):
        record = app_repo.get_record(me, record_id)
        if _active_app(me, app_id) is None or record is None or record["app_id"] != app_id:
            return _json_error(404, "그 기록을 찾을 수 없어요.")
        app_repo.delete_record(me, record_id)
        return {"ok": True}

    @app.post("/api/apps/{app_id}/status")
    def app_status(app_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        status = data.get("status") if data else None
        if status not in ("active", "archived"):
            return _bad_request()
        if app_repo.get_app(me, app_id) is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        app_repo.set_app_status(me, app_id, status)
        return {"ok": True}

    @app.post("/api/apps/{app_id}/delete")
    def app_delete(app_id: int, request: Request, me=Depends(me_db)):
        """Delete an archived app: it leaves every list and page, its records stay for the chat's
        lookups, and settings can restore or purge it. Only the one who made it."""
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        if row["owner_id"] != member_of(request)["id"]:
            return _json_error(403, "앱을 만든 사람만 지울 수 있어요.")
        if row["status"] != "archived":
            return _json_error(409, "보관한 앱만 지울 수 있어요. 먼저 보관해 주세요.")
        return {"ok": True, "kept": app_repo.delete_app(me, app_id)}

    def _deleted_app_of_owner(me, request: Request, app_id: int):
        row = app_repo.get_app(me, app_id, deleted=True)
        if row is None:
            return None, _json_error(404, "그 앱을 찾을 수 없어요.")
        if row["owner_id"] != member_of(request)["id"]:
            return None, _json_error(403, "앱을 만든 사람만 할 수 있어요.")
        return row, None

    @app.post("/api/apps/{app_id}/restore")
    def app_restore(app_id: int, request: Request, me=Depends(me_db)):
        """Bring a deleted app back to the archive."""
        row, error = _deleted_app_of_owner(me, request, app_id)
        if error is not None:
            return error
        app_repo.restore_deleted_app(me, app_id)
        return {"ok": True}

    @app.post("/api/apps/{app_id}/purge")
    def app_purge(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
        """Remove a deleted app and all its records for good. The owner types its name."""
        row, error = _deleted_app_of_owner(me, request, app_id)
        if error is not None:
            return error
        data = _as_dict(payload)
        name = data.get("name") if data else None
        if not isinstance(name, str) or name.strip() != row["name"]:
            return _bad_request("앱 이름을 그대로 적어 주세요.")
        return {"ok": True, "removed": app_repo.purge_app(me, app_id)}

    @app.post("/api/apps/{app_id}/share")
    def app_share(app_id: int, request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
        """같이 쓰기 / 나만: whether the whole family sees the app. Only the one who made it."""
        data = _as_dict(payload)
        shared = data.get("shared") if data else None
        if not isinstance(shared, bool):
            return _bad_request()
        row = app_repo.get_app(me, app_id)
        if row is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        if row["owner_id"] != member_of(request)["id"]:
            return _json_error(403, "앱을 만든 사람만 바꿀 수 있어요.")
        app_repo.set_app_shared(me, app_id, shared)
        return {"ok": True, "shared": shared}

    @app.post("/api/apps/{app_id}/remind")
    def app_remind(app_id: int, payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        on = data.get("on") if data else None
        if not isinstance(on, bool):
            return _bad_request()
        if _active_app(me, app_id) is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        app_repo.set_app_remind(me, app_id, on)
        return {"ok": True, "remind": on}

    @app.post("/api/apps/{app_id}/undo")
    def app_undo(app_id: int, me=Depends(me_db)):
        if _active_app(me, app_id) is None:
            return _json_error(404, "그 앱을 찾을 수 없어요.")
        if not app_repo.undo_app_spec(me, app_id):
            return _json_error(409, "되돌릴 이전 설계가 없어요.")
        return {"ok": True}

    @app.post("/api/apps/{app_id}/links/{index}")
    def app_link(app_id: int, index: int, me=Depends(me_db)):
        row = _active_app(me, app_id)
        links = (row or {}).get("spec", {}).get("links") or []
        if row is None or not 0 <= index < len(links):
            return _json_error(404, "그 연결을 찾을 수 없어요.")
        link = links[index]
        total = app_views.link_total(row["spec"], link, app_repo.list_records(me, app_id),
                                     today=config.today_local())
        try:
            value = fields.validate_value(link["profile_field"], total)
        except (ValueError, KeyError):
            return _bad_request("프로필에 넣을 수 없는 값이에요.")
        new_hash = profile_repo.set_profile_values(me, {link["profile_field"]: value}, source="app")
        return {"ok": True, "value": value, "profile_hash": new_hash}

    # ---- push ----

    @app.get("/api/push/key")
    def push_key():
        return {"key": push.ensure_vapid_keys()[1]}

    @app.post("/api/push/subscribe")
    def push_subscribe(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        keys = _as_dict(data.get("keys")) if data else None
        endpoint = data.get("endpoint") if data else None
        if not (isinstance(endpoint, str) and endpoint.startswith("https://") and keys
                and isinstance(keys.get("p256dh"), str) and keys["p256dh"]
                and isinstance(keys.get("auth"), str) and keys["auth"]):
            return _bad_request("알림 구독 정보가 올바르지 않아요.")
        push.upsert_subscription(me, endpoint=endpoint, p256dh=keys["p256dh"],
                                    auth=keys["auth"],
                                    user_agent=(request.headers.get("user-agent") or "")[:300] or None)
        return {"ok": True}

    @app.post("/api/push/unsubscribe")
    def push_unsubscribe(payload: Any = Body(default=None), me=Depends(me_db)):
        data = _as_dict(payload)
        endpoint = data.get("endpoint") if data else None
        if not isinstance(endpoint, str) or not endpoint:
            return _bad_request()
        push.delete_subscription(me, endpoint)
        return {"ok": True}

    @app.post("/api/push/test")
    def push_test(me=Depends(me_db)):
        return push.send_push(me, {"title": "life 알림 확인",
                                   "body": "알림이 잘 도착했어요.\n아침 브리핑은 이렇게 할 일과 혜택을 몇 줄 보여 드려요.",
                                   "url": "/settings", "tag": "test"})

    # ---- run ----

    @app.post("/api/run")
    def run_start(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
        global _run_thread
        if not member_of(request)["is_admin"]:  # it spends the model quota of the whole family
            return _json_error(403, "관리자만 실행할 수 있어요.")
        data = _as_dict(payload) or {}
        steps = data.get("steps")
        if steps is not None:
            if (not isinstance(steps, list) or not steps
                    or any(s not in RUN_STEPS for s in steps)):
                return _bad_request("실행할 단계를 확인해 주세요.")
        if _run_daily is _REAL_RUN_DAILY:
            try:
                _pipeline_module("daily")
            except PipelineUnavailable:
                return _json_error(503, "실행 기능을 지금 쓸 수 없어요.")
        with _run_lock:
            if (_run_thread is not None and _run_thread.is_alive()) \
                    or runs_repo.has_running_run(me, "daily"):
                return {"started": False}

            def target():
                try:
                    _run_daily(steps)
                except Exception:  # noqa: BLE001
                    log.exception("manual run failed")

            _run_thread = threading.Thread(target=target, name="life-run", daemon=True)
            _run_thread.start()
        return {"started": True}

    @app.get("/api/run/status")
    def run_status(me=Depends(me_db)):
        return {"running": runs_repo.has_running_run(me, "daily"),
                "runs": runs_repo.list_runs(me, limit=10)}


# --- application factory ------------------------------------------------------------------------------


@asynccontextmanager
async def _lifespan(app: FastAPI):
    init_all()
    # The workers live in this process, so a question or chat turn still marked as running at
    # start-up belongs to a server that is gone.
    family = connect_family()
    try:
        chat_repo.requeue_stale_chat_turns(family, older_than_minutes=0)
        members = family_repo.list_members(family)
    finally:
        family.close()
    for m in members:
        me = connect_member(m["id"])
        try:
            chat_repo.requeue_stale_asks(me, older_than_minutes=0)
        finally:
            me.close()
    if os.environ.get("LIFE_DISABLE_WORKER") != "1":
        try:
            _start_worker()
        except Exception as exc:  # noqa: BLE001
            log.warning("ask worker not started: %s", exc)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="life", lifespan=_lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.middleware("http")(security_middleware)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    _register_pages(app)
    _register_api(app)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        messages = {404: "찾을 수 없어요.", 405: "허용되지 않는 요청이에요."}
        message = messages.get(exc.status_code, "요청을 처리하지 못했어요.")
        if _is_api(request):
            return _json_error(exc.status_code, message)
        detail = None if exc.status_code == 404 else "주소를 확인하고 다시 시도해 주세요."
        return _error_page(request, exc.status_code, message, detail=detail)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if _is_api(request):
            return _bad_request()
        return _error_page(request, 404, "찾을 수 없어요.")

    return app
