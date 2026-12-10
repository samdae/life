"""Ticker trends of the 주식칼럼 app, as the rest of life names them. docs/impl/35-apps-stocks.md

A member types a ticker (NVDA, 005930) or a name. The worker then, in this order:
1. resolve: the symbol and the company's name (Yahoo Finance search, no key);
2. social: the last 30 days of StockTwits, Polymarket, Hacker News (the last30days engine, run
   as a program with the sources named: without keys, Reddit and the web search are blocked here);
3. news: Google News RSS for the last 30 days (Korean for a Korean listing, English otherwise);
4. columns: up to 5 of GANT's 컬럼인사이트 columns, by relevance to the company's name;
5. summary: one model call (task stock_trend, on the main provider) writes the trend from those
   numbered sources only, and code keeps only the references that exist.
Everything is kept in me.db's stock_trends, so the page and the chat can read it again.

The work is in the modules beside this one, and this module keeps their names in one place:

    repo      the stock_trends table: the queue and what was gathered and written
    symbols   which stock is meant: suggest (Naver), resolve (Yahoo)
    gather    the sources: social, news, columns
    summary   the model call and its answer, cleaned
    worker    run (one trend, the steps in order) and the thread that takes the queued ones

The names here are the same objects as there. Code inside this app calls the module that has the
work (`repo.get`, `symbols.suggest`), and a test that replaces one patches it there.
"""

from __future__ import annotations

from life.apps.stocks import repo
from life.apps.stocks.gather import MAX_COLUMNS, MAX_NEWS, MAX_SOCIAL, SOCIAL_SOURCES, columns, last30days_script, news, social
from life.apps.stocks.repo import TrendGone, create, delete, get, list_for, recent_done, recover
from life.apps.stocks.summary import MOODS, clean_result, sources_text, summarize
from life.apps.stocks.symbols import CODE, MAX_QUERY, MAX_SUGGEST, NAVER_AC, SUGGEST_SECONDS, UA, clean_name, resolve, suggest
from life.apps.stocks.worker import (P_COLUMNS, P_NEWS, P_RESOLVE, P_SOCIAL, P_SUMMARY, process_next, run,
                                     start_worker, stop_worker)

__all__ = [
    # repo
    "TrendGone", "create", "delete", "get", "list_for", "recent_done", "recover",
    # symbols
    "CODE", "MAX_QUERY", "MAX_SUGGEST", "NAVER_AC", "SUGGEST_SECONDS", "UA", "clean_name", "resolve", "suggest",
    # gather
    "MAX_COLUMNS", "MAX_NEWS", "MAX_SOCIAL", "SOCIAL_SOURCES", "columns", "last30days_script", "news", "social",
    # summary
    "MOODS", "clean_result", "sources_text", "summarize",
    # worker
    "P_COLUMNS", "P_NEWS", "P_RESOLVE", "P_SOCIAL", "P_SUMMARY", "process_next", "run", "start_worker",
    "stop_worker",
    # here
    "CHAT_HEAD", "CHAT_NONE", "chat_text",
]


CHAT_HEAD = ("그 사람이 최근 찾아본 종목의 정리다. 물으면 이것으로 답한다. 없는 종목이나 새 동향을 찾아 달라고 하면 "
             "stocks.trend를 고르고(그 일이 없으면 stocks_ticker 화면을 열어 찾아보라고 한다), 찾아본 것을 지워 달라고 "
             "하면 stocks.trend_delete에 [동향 N]의 N을 쓴다. 사고팔라는 말은 하지 않는다.")
CHAT_NONE = "(찾아본 종목 없음)"


def chat_text(family, member_id: int) -> str:
    """What the chat is told of the member's trends (Report.context): how to use them, then a line
    each with its number: the ones still being put together, then the last finished ones."""
    lines = []
    for t in repo.list_for(family, member_id, limit=10):
        if t["status"] in repo.WAITING:
            lines.append(f"- [동향 {t['id']}] {t.get('name') or t['query']}: 아직 정리하는 중")
    for t in repo.recent_done(family, member_id):
        r = t.get("result") or {}
        day = (t.get("finished_at") or "")[:10]
        lines.append(f"- [동향 {t['id']}] {day} {t.get('name') or t['query']}({t.get('symbol') or t['query']}): "
                     f"[{r.get('mood', '')}] {r.get('headline', '')} — {r.get('summary', '')[:300]}")
    return "\n".join([CHAT_HEAD, *(lines or [CHAT_NONE])])
