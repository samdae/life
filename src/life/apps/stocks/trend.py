"""Ticker trends of the 주식칼럼 app. See IMPLEMENTATION 8.19.

A member types a ticker (NVDA, 005930) or a name. The worker then, in this order:
1. resolve: the symbol and the company's name (Yahoo Finance search, no key);
2. social: the last 30 days of StockTwits, Polymarket, Hacker News (the last30days engine, run
   as a program with the sources named: without keys, Reddit and the web search are blocked here);
3. news: Google News RSS for the last 30 days (Korean for a Korean listing, English otherwise);
4. columns: up to 5 of GANT's 컬럼인사이트 columns, by relevance to the company's name;
5. summary: one model call (task stock_trend, on the main provider) writes the trend from those
   numbered sources only, and code keeps only the references that exist.
Everything is kept in me.db's stock_trends, so the page and the chat can read it again.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable

from life.core import config
from life.core.db import conn as db_conn
from life.core.llm.provider import LLMProvider, get_provider, load_schema, render_prompt
from life.apps.stocks import gant

log = logging.getLogger("life.stocks")

MAX_QUERY = 40
MAX_SOCIAL = 20
MAX_NEWS = 15
MAX_COLUMNS = 5
UA = "Mozilla/5.0 (life personal app)"
SOCIAL_SOURCES = "stocktwits,polymarket,hackernews,grounding"
MOODS = ("좋아지는 중", "나빠지는 중", "엇갈림", "조용함")

P_RESOLVE = "종목을 찾는 중이에요"
P_SOCIAL = "SNS를 모으는 중이에요 (1~3분)"
P_NEWS = "뉴스를 모으는 중이에요"
P_COLUMNS = "관련 컬럼을 찾는 중이에요"
P_SUMMARY = "동향을 정리하는 중이에요 (1~3분)"


# --- store (me.db) ----------------------------------------------------------------------------


def _row(r) -> dict:
    d = dict(r)
    d["sources"] = json.loads(d.pop("sources_json") or "null") or {}
    d["result"] = json.loads(d.pop("result_json") or "null")
    return d


def create(family, member_id: int, query: str, name: str | None = None) -> int:
    """query: a code ("005930", "NVDA") or the words typed; name: the stock's name when the member
    picked it from the suggestions (it stands when Yahoo does not know the code)."""
    cur = family.execute("INSERT INTO stock_trends (member_id, query, name, status, progress, created_at) "
                         "VALUES (?, ?, ?, 'queued', '기다리는 중이에요', ?)",
                         (member_id, query, name or None, config.now_iso()))
    family.commit()
    return int(cur.lastrowid)


def get(family, trend_id: int) -> dict | None:
    r = family.execute("SELECT * FROM stock_trends WHERE id = ?", (trend_id,)).fetchone()
    return _row(r) if r else None


def list_for(family, member_id: int, limit: int = 20) -> list[dict]:
    rows = family.execute("SELECT * FROM stock_trends WHERE member_id = ? ORDER BY id DESC LIMIT ?",
                          (member_id, limit)).fetchall()
    return [_row(r) for r in rows]


def recent_done(family, member_id: int, limit: int = 5) -> list[dict]:
    rows = family.execute("SELECT * FROM stock_trends WHERE member_id = ? AND status = 'done' "
                          "ORDER BY id DESC LIMIT ?", (member_id, limit)).fetchall()
    return [_row(r) for r in rows]


class TrendGone(Exception):
    """The trend was deleted while the worker had it: the job stops (before the model call if it can)."""


def _set(family, trend_id: int, **values: Any) -> None:
    cols = ", ".join(f"{k} = ?" for k in values)
    cur = family.execute(f"UPDATE stock_trends SET {cols} WHERE id = ?", (*values.values(), trend_id))
    family.commit()
    if cur.rowcount == 0:
        raise TrendGone(trend_id)


def delete(family, member_id: int, trend_id: int) -> bool:
    """Deletes one of the member's trends (any status; a running one stops at its next step).
    False when there is no such trend of theirs."""
    cur = family.execute("DELETE FROM stock_trends WHERE id = ? AND member_id = ?", (trend_id, member_id))
    family.commit()
    return cur.rowcount > 0


def recover(family) -> int:
    """Trends left running by a server that went down are failed (one worker runs them, so when it
    starts none can be running). Returns how many."""
    cur = family.execute("UPDATE stock_trends SET status = 'error', error = '중간에 멈췄어요. 다시 찾아 주세요.', "
                         "progress = NULL, finished_at = ? WHERE status = 'running'", (config.now_iso(),))
    family.commit()
    return cur.rowcount


def _claim(family) -> dict | None:
    """The oldest queued trend, marked running."""
    r = family.execute("SELECT * FROM stock_trends WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    if r is None:
        return None
    family.execute("UPDATE stock_trends SET status = 'running' WHERE id = ? AND status = 'queued'", (r["id"],))
    family.commit()
    return _row(r)


# --- 1. resolve -----------------------------------------------------------------------------------

_SUFFIX = re.compile(r"[,\s]+(Corporation|Corp\.?|Incorporated|Inc\.?|Co\.?,?\s*Ltd\.?|Ltd\.?|Holdings?|"
                     r"plc|N\.V\.|S\.A\.|Company|Group)$", re.I)
_HANGUL = re.compile(r"[가-힣]")


def _http(url: str, timeout: int = 15) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def clean_name(name: str) -> str:
    name = re.sub(r"\(주\)|㈜|주식회사", "", name or "").strip()
    for _ in range(2):
        name = _SUFFIX.sub("", name).strip()
    return name


def _english_name(symbol: str, fetch: Callable[[str], bytes]) -> str | None:
    """A Korean listing's English name from Yahoo's US edition ("Samsung Electronics"), for the SNS
    search; None when it has none."""
    url = ("https://query2.finance.yahoo.com/v1/finance/search?" +
           urllib.parse.urlencode({"q": symbol, "quotesCount": 3, "newsCount": 0, "lang": "en-US", "region": "US"}))
    try:
        quotes = json.loads(fetch(url)).get("quotes") or []
    except Exception:  # noqa: BLE001 - the short name stays
        return None
    for x in quotes:
        if isinstance(x, dict) and x.get("symbol") == symbol:
            name = clean_name(str(x.get("longname") or ""))
            return name if name and not _HANGUL.search(name) else None
    return None


NAVER_AC = "https://ac.stock.naver.com/ac"
MAX_SUGGEST = 8
SUGGEST_SECONDS = 600
CODE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.\-]{0,14}$")
_KR_CODE = re.compile(r"^[0-9][0-9A-Z]{5}$")  # 005930, 0004V0
_suggested: dict[str, tuple[float, list[dict]]] = {}


def suggest(q: str, fetch: Callable[[str], bytes] | None = None) -> list[dict]:
    """[{code, name, market, nation}]: stocks whose Korean or English name or code begins like q, from
    Naver's stock autocomplete (no key; Korean and US listings). Raises when Naver does not answer.
    Kept for 10 minutes when it comes from the network, so typing does not ask twice."""
    q = " ".join((q or "").split())[:MAX_QUERY]
    if not q:
        return []
    cached = _suggested.get(q.lower()) if fetch is None else None
    if cached and time.monotonic() - cached[0] < SUGGEST_SECONDS:
        return cached[1]
    url = NAVER_AC + "?" + urllib.parse.urlencode({"q": q, "target": "stock"})
    data = json.loads((fetch or _http)(url))
    out = []
    for x in data.get("items") or [] if isinstance(data, dict) else []:
        if not isinstance(x, dict) or x.get("category", "stock") != "stock":
            continue
        code, name = str(x.get("code") or "").strip(), html.unescape(str(x.get("name") or "")).strip()
        if code and name and CODE.match(code):
            out.append({"code": code, "name": name[:60], "market": str(x.get("typeName") or x.get("typeCode") or ""),
                        "nation": str(x.get("nationCode") or "")})
    out = out[:MAX_SUGGEST]
    if fetch is None:
        if len(_suggested) > 500:
            _suggested.clear()
        _suggested[q.lower()] = (time.monotonic(), out)
    return out


def _korean_name_of(code: str, fetch: Callable[[str], bytes]) -> str | None:
    """The Korean name Naver gives a code ("NVDA" → "엔비디아"), for the column search."""
    try:
        return next((x["name"] for x in suggest(code, fetch) if x["code"].upper() == code.upper()), None)
    except Exception:  # noqa: BLE001
        return None


def resolve(query: str, fetch: Callable[[str], bytes] = _http, name: str | None = None) -> dict:
    """{query, symbol, ticker, name, name_en, name_ko, exchange, korean}. A Korean name typed is
    turned into its code first (suggest). name: the name picked from the suggestions. Without an
    answer from Yahoo the code (or the words typed) and the name picked stand in."""
    q, known = query.strip(), (name or "").strip() or None
    if _HANGUL.search(q):
        try:
            items = suggest(q, fetch)
        except Exception as exc:  # noqa: BLE001
            log.info("stocks: suggest failed for %r: %s", q, exc)
            items = []
        pick = next((x for x in items if x["name"] == q), items[0] if items else None)
        if pick is not None:
            q, known = pick["code"], pick["name"]
    hangul = bool(_HANGUL.search(q))
    korean_code = bool(_KR_CODE.match(q.upper()))
    fallback = {"query": q, "symbol": None, "ticker": None if hangul else q.upper(), "name": known or q,
                "name_en": q if not hangul else (known or q), "name_ko": known if known and _HANGUL.search(known) else None,
                "exchange": None, "korean": hangul or korean_code}
    if hangul:
        return fallback
    url = ("https://query2.finance.yahoo.com/v1/finance/search?" +
           urllib.parse.urlencode({"q": q, "quotesCount": 6, "newsCount": 0, "lang": "ko-KR", "region": "KR"}))
    try:
        quotes = json.loads(fetch(url)).get("quotes") or []
    except Exception as exc:  # noqa: BLE001 - the typed words still work
        log.info("stocks: yahoo search failed for %r: %s", q, exc)
        quotes = []
    quotes = [x for x in quotes if isinstance(x, dict) and x.get("symbol") and x.get("quoteType") in ("EQUITY", "ETF")]
    if not quotes:
        return fallback
    up = q.upper()
    best = next((x for x in quotes if x["symbol"].upper() == up or x["symbol"].split(".")[0].upper() == up), quotes[0])
    symbol = best["symbol"]
    korean = symbol.endswith((".KS", ".KQ"))
    long_name, short_name = str(best.get("longname") or ""), str(best.get("shortname") or "")
    name_en = clean_name(short_name if korean else (long_name or short_name)) or symbol
    if korean:  # the Korean edition names it in Hangul and shortens the English ("SamsungElec")
        name_en = _english_name(symbol, fetch) or name_en
        name = clean_name(long_name) if _HANGUL.search(long_name) else (known or name_en)
        name_ko = name if _HANGUL.search(name) else None
    else:
        name = name_en
        name_ko = known if known and _HANGUL.search(known) else _korean_name_of(symbol.split(".")[0], fetch)
    return {"query": q, "symbol": symbol, "ticker": symbol.split(".")[0], "name": name or name_en,
            "name_en": name_en, "name_ko": name_ko, "exchange": best.get("exchange"), "korean": korean}


# --- 2. social (last30days) -------------------------------------------------------------------------


def last30days_script() -> Path:
    configured = config.settings().last30days_script
    if configured:
        return Path(configured)
    return Path.home() / ".codex" / "skills" / "last30days" / "scripts" / "last30days.py"


def social(info: dict, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[list[dict], str | None]:
    """([{source, title, url, published_at, engagement, summary}], a note when it could not run)."""
    script = last30days_script()
    if not script.is_file():
        return [], "last30days가 이 PC에 없어서 SNS는 모으지 못했어요."
    ticker = info.get("ticker") if not info.get("korean") else None
    topic = f"${ticker} {info['name_en']}" if ticker else info["name_en"]
    args = [sys.executable, "-X", "utf8", str(script), topic, "--research-only", "--search", SOCIAL_SOURCES,
            "--emit=json", "--no-browser-cookies", "--days", "30"]
    if ticker:
        args += ["--ticker", f"{ticker}:{info['name_en']}"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CLAUDE_CODE"))}
    env.update({"LAST30DAYS_MEMORY_DIR": "", "LAST30DAYS_ALLOW_ENGINE_PLAN": "1", "PYTHONIOENCODING": "utf-8"})
    work = config.work_dir() / "last30days"
    work.mkdir(parents=True, exist_ok=True)
    try:
        done = run(args, cwd=str(work), env=env, capture_output=True, timeout=config.settings().stock_trend_seconds,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return [], "SNS 수집이 너무 오래 걸려서 멈췄어요."
    except OSError as exc:
        return [], f"SNS 수집을 시작하지 못했어요 ({exc})."
    if done.returncode != 0:
        log.warning("stocks: last30days exit %s: %s", done.returncode, (done.stderr or b"")[-400:])
        return [], "SNS 수집이 실패했어요."
    try:
        data = json.loads((done.stdout or b"").decode("utf-8"))
    except ValueError:
        return [], "SNS 수집 결과를 읽지 못했어요."
    rows = []
    for r in data.get("results") or []:
        if not isinstance(r, dict) or not r.get("title"):
            continue
        rows.append({"source": str(r.get("source") or ""), "title": html.unescape(str(r["title"]))[:300],
                     "url": str(r.get("url") or ""), "published_at": str(r.get("published_at") or "")[:10],
                     "engagement": r.get("engagement"),
                     "summary": html.unescape(str(r.get("summary") or ""))[:400],
                     "score": float(r.get("relevance_score") or 0)})
    rows.sort(key=lambda r: -r["score"])
    return rows[:MAX_SOCIAL], None if rows else "최근 30일 SNS에서 찾은 글이 없어요."


# --- 3. news (Google News RSS) ---------------------------------------------------------------------


def news(info: dict, fetch: Callable[[str], bytes] = _http) -> tuple[list[dict], str | None]:
    if info.get("korean"):
        words, lang = info["name"], {"hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    else:
        words, lang = f"{info.get('ticker') or ''} {info['name_en']}".strip(), {"hl": "en-US", "gl": "US", "ceid": "US:en"}
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": f"{words} when:30d", **lang})
    try:
        root = ET.fromstring(fetch(url))
    except Exception as exc:  # noqa: BLE001
        log.info("stocks: news failed for %r: %s", words, exc)
        return [], "뉴스를 가져오지 못했어요."
    rows, seen = [], set()
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3].strip()
        if not title or title in seen:
            continue
        seen.add(title)
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc)
        except (TypeError, ValueError):
            when = None
        rows.append({"title": title[:300], "source": source, "url": (item.findtext("link") or "").strip(),
                     "published_at": when.strftime("%Y-%m-%d") if when else "", "_when": when})
    rows.sort(key=lambda r: r["_when"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    for r in rows:
        r.pop("_when")
    return rows[:MAX_NEWS], None


# --- 4. columns (GANT) --------------------------------------------------------------------------------


def columns(info: dict) -> tuple[list[dict], str | None]:
    try:
        found = gant.search(q=info.get("name_ko") or info["name"], limit=MAX_COLUMNS)  # the columns are Korean
        rows = []
        for p in (found.get("posts") or [])[:MAX_COLUMNS]:
            detail = gant.column(p.get("post_id")) or {}
            comment = detail.get("comment") or {}
            rows.append({"post_id": p.get("post_id"), "title": p.get("title"),
                         "published_at": str(p.get("published_at") or "")[:10],
                         "summary": str(comment.get("summary") or "")[:600],
                         "takeaway": str(comment.get("takeaway") or "")[:600],
                         "watch": str(comment.get("watch") or "")[:300]})
        return rows, None
    except gant.GantUnavailable as exc:
        log.info("stocks: GANT unavailable: %s", exc)
        return [], "GANT가 꺼져 있어서 컬럼은 찾지 못했어요."


# --- 5. summary ------------------------------------------------------------------------------------


def sources_text(sources: dict) -> str:
    """The numbered sources the prompt gets: S1.. (SNS), N1.. (news), C1.. (columns)."""
    lines = []
    for i, r in enumerate(sources.get("social") or [], 1):
        lines.append(f"[S{i}] ({r['source']}, {r['published_at']}) {r['title']}"
                     + (f" — {r['summary'][:200]}" if r.get("summary") else ""))
    for i, r in enumerate(sources.get("news") or [], 1):
        lines.append(f"[N{i}] ({r['source']}, {r['published_at']}) {r['title']}")
    for i, r in enumerate(sources.get("columns") or [], 1):
        lines.append(f"[C{i}] (메르 컬럼, {r['published_at']}) {r['title']}\n  요약: {r['summary']}\n"
                     f"  GANT 해석: {r['takeaway']}\n  다음에 볼 점: {r['watch']}")
    return "\n".join(lines) or "(모은 자료 없음)"


def _refs(sources: dict) -> set[str]:
    return ({f"S{i}" for i in range(1, len(sources.get("social") or []) + 1)}
            | {f"N{i}" for i in range(1, len(sources.get("news") or []) + 1)}
            | {f"C{i}" for i in range(1, len(sources.get("columns") or []) + 1)})


def clean_result(data: dict, sources: dict) -> dict:
    known = _refs(sources)
    points = []
    for p in data.get("points") or []:
        if isinstance(p, dict) and str(p.get("text") or "").strip():
            refs = [r for r in (p.get("refs") or []) if isinstance(r, str) and r.strip().upper() in known]
            points.append({"text": str(p["text"]).strip(), "refs": [r.strip().upper() for r in refs]})
    mood = data.get("mood") if data.get("mood") in MOODS else "엇갈림"
    return {"headline": str(data.get("headline") or "").strip(), "mood": mood,
            "summary": str(data.get("summary") or "").strip(), "points": points,
            "columns_view": str(data.get("columns_view") or "").strip(),
            "watch": [str(w).strip() for w in data.get("watch") or [] if str(w).strip()]}


def summarize(info: dict, sources: dict, provider: LLMProvider) -> dict:
    prompt = render_prompt("stock_trend", today=config.today_local().isoformat(), company=info["name"],
                           ticker=info.get("symbol") or info.get("ticker") or info["query"],
                           sources=sources_text(sources))
    data = provider.run("stock_trend", prompt, schema=load_schema("stock_trend"), tier="smart").data
    return clean_result(data, sources)


# --- the job ---------------------------------------------------------------------------------------


def run(family, trend: dict, provider: LLMProvider | None = None, *, fetch: Callable[[str], bytes] = _http,
        run_program: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
    tid = trend["id"]
    try:
        _set(family, tid, progress=P_RESOLVE)
        info = resolve(trend["query"], fetch, name=trend.get("name"))
        _set(family, tid, symbol=info.get("symbol") or info.get("ticker"), name=info.get("name_ko") or info["name"],
             progress=P_SOCIAL)
        notes = []
        social_rows, note = social(info, run_program)
        notes += [note] if note else []
        _set(family, tid, progress=P_NEWS)
        news_rows, note = news(info, fetch)
        notes += [note] if note else []
        _set(family, tid, progress=P_COLUMNS)
        column_rows, note = columns(info)
        notes += [note] if note else []
        sources = {"info": info, "social": social_rows, "news": news_rows, "columns": column_rows, "notes": notes}
        _set(family, tid, sources_json=json.dumps(sources, ensure_ascii=False), progress=P_SUMMARY)
        if not (social_rows or news_rows or column_rows):
            raise RuntimeError("모은 자료가 없어요. 티커나 이름을 확인해 주세요.")
        result = summarize(info, sources, provider or get_provider())
        _set(family, tid, result_json=json.dumps(result, ensure_ascii=False), status="done", progress=None,
             finished_at=config.now_iso())
    except TrendGone:
        log.info("stocks: trend %s was deleted while it ran; stopped", tid)
    except Exception as exc:  # noqa: BLE001 - the page shows it
        log.warning("stocks: trend %s failed: %s", tid, exc)
        message = str(exc) if isinstance(exc, RuntimeError) else "동향을 정리하지 못했어요. 잠시 뒤에 다시 찾아 주세요."
        try:
            _set(family, tid, status="error", error=message, progress=None, finished_at=config.now_iso())
        except TrendGone:
            pass


def process_next(provider: LLMProvider | None = None) -> bool:
    family = db_conn.connect_family()
    try:
        trend = _claim(family)
        if trend is None:
            return False
        run(family, trend, provider)
        return True
    finally:
        family.close()


_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop(poll_seconds: float) -> None:
    try:
        family = db_conn.connect_family()
        try:
            recover(family)
        finally:
            family.close()
    except Exception:  # noqa: BLE001
        log.exception("stock trend recovery failed")
    while not _stop.is_set():
        did = False
        try:
            did = process_next()
        except Exception:  # noqa: BLE001
            log.exception("stock trend worker iteration failed")
        if not did:
            _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = 2.0) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-stock-trends", daemon=True)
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


def chat_text(family, member_id: int) -> str:
    """The member's last trends, a line each, for the chat's prompt."""
    lines = []
    for t in recent_done(family, member_id):
        r = t.get("result") or {}
        day = (t.get("finished_at") or "")[:10]
        lines.append(f"- {day} {t.get('name') or t['query']}({t.get('symbol') or t['query']}): "
                     f"[{r.get('mood', '')}] {r.get('headline', '')} — {r.get('summary', '')[:300]}")
    return "\n".join(lines) or "(없음)"
