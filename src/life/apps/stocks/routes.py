"""주식칼럼: GANT's columns (데일리, 보관함, one column) and 티커 (a stock's trend, looked into by the trend worker).

docs/impl/35-apps-stocks.md"""

from __future__ import annotations

import logging
import re
import urllib.parse
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import Response

from life.apps.stocks import actions as stock_actions  # importing it registers stocks.trend, stocks.trend_delete
from life.apps.stocks import gant, repo, report, symbols, worker
from life.apps.stocks.app import APP
from life.core import actions, registry
from life.core.context import Ctx
from life.core.web import server
from life.core.web.server import as_dict, error_page, family_db, json_error, me_db, member_of

log = logging.getLogger("life.web")
router = APIRouter()

GANT_DOWN = "GANT가 꺼져 있어서 컬럼을 불러오지 못했어요. PC에서 GANT(TradingAgents V4)가 켜져 있는지 확인해 주세요."


TITLES = {"stocks_columns": "컬럼인사이트 · 주식칼럼 · life", "stocks_ticker": "티커 동향 · 주식칼럼 · life"}


def _stocks_page(request: Request, name: str, stocks_tab: str, data: dict, *, title: str | None = None,
                 back: str | None = None) -> Response:
    """A page of the app (ui/*.page.tsx), drawn in its frame (ui/parts.tsx StocksFrame): the app, the
    tab that is open, where the back arrow goes."""
    frame = {"app": {"name": APP.name, "icon": APP.icon, "color": APP.color}, "tab": stocks_tab, "back": back}
    return server.page(request, name, {**data, "frame": frame}, title=title or TITLES[name], tab="apps",
                       app_mode=True)


def _daily_post(p: dict) -> dict:
    return {k: p.get(k) for k in ("post_id", "title", "published_at", "summary", "takeaway", "watch", "basis")}


def _found_post(p: dict) -> dict:
    return {k: p.get(k) for k in ("post_id", "title", "published_at", "channels")}


def _columns_down(request: Request) -> Response:
    return _stocks_page(request, "stocks_columns", "columns",
                        {"q": "", "tag": "", "page": 1, "day": "", "daily": None, "found": None,
                         "error": GANT_DOWN, "here": "/stocks", "archive": False, "page_base": "/stocks?page=",
                         "tag_label": "", "pages": 1})


@router.get("/stocks")
def stocks_columns(request: Request, q: str = "", tag: str = "", page: int = 1, day: str = "",
                   view: str = ""):
    """컬럼인사이트, laid out as GANT's viewer (#/columns): 데일리 (one day's columns, the latest by
    default, then the 5 archive columns before them) or 보관함 (everything newest first, searched
    by meaning (q, by relevance) or by tag, 20 a page)."""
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
    return _stocks_page(request, "stocks_columns", "columns", {
        "q": q, "tag": tag, "page": page, "day": day, "error": error, "archive": archive,
        "daily": {"day": daily.get("day"), "total": daily.get("total"),
                  "posts": [_daily_post(p) for p in daily.get("posts") or []]} if daily else None,
        "found": {"total": total, "posts": [_found_post(p) for p in found.get("posts") or []]} if found else None,
        "here": here, "here_q": urllib.parse.quote(here, safe="/"),
        "page_base": "/stocks?" + urllib.parse.urlencode({**query, "page": ""}),
        "tag_label": tag_info.get("label") if isinstance(tag_info, dict) else tag,
        "pages": max(1, -(-total // gant.PAGE_SIZE))})


def _related(r: dict) -> dict:
    v = r.get("verification")
    return {"post_id": r.get("post_id"), "title": r.get("title"), "published_at": r.get("published_at"),
            "kind": r.get("kind"), "reason": r.get("reason"),
            "verification": {k: v.get(k) for k in ("kind", "insight", "reason", "direction", "question")}
            if isinstance(v, dict) and v else None}


@router.get("/stocks/columns/{post_id}")
def stocks_column(post_id: str, request: Request, back: str = "", tab: str = ""):
    """One column as GANT's viewer shows it: GANT 해석, 본문 and 함께 읽기 as tabs."""
    back = back if back.startswith("/stocks") and "//" not in back else "/stocks"
    try:
        detail = gant.column(post_id)
    except gant.GantUnavailable:
        return _columns_down(request)
    if detail is None:
        return error_page(request, 404, "그 컬럼을 찾을 수 없어요.")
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
    c = {k: detail.get(k) for k in ("post_id", "title", "published_at", "category", "summary_ko", "preview",
                                     "author", "url", "license_url")}
    c["tags"] = [{k: t.get(k) for k in ("key", "label", "count")} for t in detail.get("tags") or []
                 if isinstance(t, dict)]
    c["series"] = [{"title": s.get("title"),
                    "entries": [{k: e.get(k) for k in ("post_id", "label", "title", "published_at")}
                                for e in s.get("entries") or [] if isinstance(e, dict)]}
                   for s in detail.get("series") or [] if isinstance(s, dict)]
    c["comment"] = {k: comment.get(k) for k in ("takeaway", "watch", "basis", "generated_at", "summary")} \
        if detail.get("comment") else None
    return _stocks_page(request, "stocks_column", "columns", {
        "c": c, "read_tab": tab, "groups": [{"title": g["title"], "posts": [_related(r) for r in g["posts"]]}
                                            for g in groups],
        "back_qs": urllib.parse.urlencode({"back": back}), "body_label": body_label,
        "back_label": "컬럼 보관함" if from_archive
        else "티커 동향" if back.startswith("/stocks/ticker") else "컬럼 데일리",
        "digest": summary if summary and summary not in (str(comment.get("takeaway") or "").strip(),
                                                         str(comment.get("watch") or "").strip()) else "",
        "related_count": sum(len(g["posts"]) for g in groups),
        "consulted": [{"post_id": r.get("post_id"), "title": r.get("title")} for r in related
                      if r.get("post_id") in consulted_ids],
        "paragraphs": [p.strip() for p in re.split(r"\n\s*\n", detail.get("text") or "") if p.strip()],
    }, title=f"{detail.get('title') or ''} · 주식칼럼 · life", back=back)


def _trend_row(t: dict) -> dict:
    r = t.get("result")
    return {"id": t["id"], "query": t["query"], "name": t.get("name"), "symbol": t.get("symbol"),
            "status": t["status"], "created_at": t["created_at"],
            "result": {"mood": r.get("mood"), "headline": r.get("headline")} if isinstance(r, dict) else None}


@router.get("/stocks/ticker")
def stocks_ticker(request: Request, family=Depends(family_db)):
    """티커: a box for a ticker and the member's earlier trends."""
    return _stocks_page(request, "stocks_ticker", "ticker",
                        {"trends": [_trend_row(t) for t in repo.list_for(family, member_of(request)["id"])]})


@router.get("/stocks/ticker/{trend_id}")
def stocks_trend(trend_id: int, request: Request, family=Depends(family_db)):
    row = repo.get(family, trend_id)
    if row is None or row["member_id"] != member_of(request)["id"]:
        return error_page(request, 404, stock_actions.NOT_FOUND)
    t = {k: row.get(k) for k in ("id", "query", "name", "symbol", "status", "progress", "error", "created_at",
                                  "result", "sources")}
    return _stocks_page(request, "stocks_trend", "ticker", {"t": t},
                        title=f"{row.get('name') or row['query']} 동향 · 주식칼럼 · life", back="/stocks/ticker")


# ---- JSON API ----


@router.post("/api/stocks/trends")
def stocks_trend_new(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """A ticker or a name to look into: the action stocks.trend (actions.py), which queues it for the
    trend worker. A stock picked from the suggestions comes with its code and name."""
    data = as_dict(payload) or {}
    # anything that is not text is left out, as before: the action then says what is wrong with the words
    args = {"query": data["query"] if isinstance(data.get("query"), str) else ""}
    args.update({key: data[key] for key in ("code", "name") if isinstance(data.get(key), str)})
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "stocks.trend", args)


@router.get("/api/stocks/suggest")
def stocks_suggest(request: Request, q: str = ""):
    """Stocks for the ticker box as the member types (Naver's autocomplete through the server)."""
    q = " ".join(q.split())[:symbols.MAX_QUERY]
    if not q:
        return {"items": []}
    try:
        return {"items": symbols.suggest(q)}
    except Exception as exc:  # noqa: BLE001 - the box still takes what is typed
        log.info("stocks: suggest failed: %s", exc)
        return {"items": [], "error": "추천 종목을 불러오지 못했어요."}


@router.get("/api/stocks/trends/{trend_id}")
def stocks_trend_state(trend_id: int, request: Request, family=Depends(family_db)):
    row = repo.get(family, trend_id)
    if row is None or row["member_id"] != member_of(request)["id"]:
        return json_error(404, stock_actions.NOT_FOUND)
    return {"status": row["status"], "progress": row["progress"], "error": row["error"]}


@router.post("/api/stocks/trends/{trend_id}/delete")
def stocks_trend_delete(trend_id: int, request: Request, me=Depends(me_db)):
    """찾아본 종목 지우기: the action stocks.trend_delete (actions.py)."""
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "stocks.trend_delete", {"trend_id": trend_id})


APP.report = report.build
registry.add_worker(worker.start_worker)
