"""What a trend is written from: the sources of one stock, gathered. docs/impl/35-apps-stocks.md

- social: the last 30 days of StockTwits, Polymarket, Hacker News (the last30days engine, run as a
  program with the sources named: without keys, Reddit and the web search are blocked here);
- news: Google News RSS for the last 30 days (Korean for a Korean listing, English otherwise);
- columns: up to 5 of GANT's 컬럼인사이트 columns, by relevance to the company's name.
Each takes the stock as symbols.resolve gives it and returns (rows, a note when it could not or found
nothing). A source that fails is a note, never an error: the trend is written from the others.
"""

from __future__ import annotations

import html
import json
import logging
import os
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable

from life.apps.stocks import gant, symbols
from life.core import config

log = logging.getLogger("life.stocks")

MAX_SOCIAL = 20
MAX_NEWS = 15
MAX_COLUMNS = 5
SOCIAL_SOURCES = "stocktwits,polymarket,hackernews,grounding"


# --- social (last30days) ----------------------------------------------------------------------------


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


# --- news (Google News RSS) -------------------------------------------------------------------------


def news(info: dict, fetch: Callable[[str], bytes] = symbols.http_get) -> tuple[list[dict], str | None]:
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


# --- columns (GANT) ---------------------------------------------------------------------------------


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
