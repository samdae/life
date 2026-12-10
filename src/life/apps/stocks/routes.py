"""주식칼럼: GANT's columns (데일리, 보관함, one column) and 티커 (a stock's trend, looked into by the trend worker).

docs/impl/35-apps-stocks.md"""

from __future__ import annotations

import logging
import re
import urllib.parse
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import Response

from life.apps.stocks import gant, report, trend
from life.apps.stocks.app import APP
from life.core import registry
from life.core.web.server import as_dict, bad_request, error_page, family_db, json_error, member_of, render

log = logging.getLogger("life.web")
router = APIRouter()

GANT_DOWN = "GANT가 꺼져 있어서 컬럼을 불러오지 못했어요. PC에서 GANT(TradingAgents V4)가 켜져 있는지 확인해 주세요."


def _stocks_page(request: Request, name: str, stocks_tab: str, **context: Any) -> Response:
    return render(request, name, tab="apps", app_mode=True, sys_app=APP, stocks_tab=stocks_tab,
                  **context)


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
    return _stocks_page(request, "stocks_columns.html", "columns", q=q, tag=tag, page=page, day=day,
                        daily=daily, found=found, error=error, here=here, archive=archive,
                        page_base="/stocks?" + urllib.parse.urlencode({**query, "page": ""}),
                        tag_label=tag_info.get("label") if isinstance(tag_info, dict) else tag,
                        pages=max(1, -(-total // gant.PAGE_SIZE)))


@router.get("/stocks/columns/{post_id}")
def stocks_column(post_id: str, request: Request, back: str = "", tab: str = ""):
    """One column as GANT's viewer shows it: GANT 해석, 본문 and 함께 읽기 as tabs."""
    back = back if back.startswith("/stocks") and "//" not in back else "/stocks"
    try:
        detail = gant.column(post_id)
    except gant.GantUnavailable:
        return _stocks_page(request, "stocks_columns.html", "columns", q="", tag="", page=1, day="", daily=None,
                            found=None, error=GANT_DOWN, here="/stocks", archive=False, page_base="/stocks?page=",
                            tag_label="", pages=1)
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


@router.get("/stocks/ticker")
def stocks_ticker(request: Request, family=Depends(family_db)):
    """티커: a box for a ticker and the member's earlier trends."""
    return _stocks_page(request, "stocks_ticker.html", "ticker",
                        trends=trend.list_for(family, member_of(request)["id"]))


@router.get("/stocks/ticker/{trend_id}")
def stocks_trend(trend_id: int, request: Request, family=Depends(family_db)):
    row = trend.get(family, trend_id)
    if row is None or row["member_id"] != member_of(request)["id"]:
        return error_page(request, 404, "그 동향을 찾을 수 없어요.")
    return _stocks_page(request, "stocks_trend.html", "ticker", t=row, sys_back="/stocks/ticker")


# ---- JSON API ----


@router.post("/api/stocks/trends")
def stocks_trend_new(request: Request, payload: Any = Body(default=None), family=Depends(family_db)):
    """A ticker or a name to look into: queued for the trend worker (life/apps/stocks/trend.py)."""
    data = as_dict(payload) or {}
    raw, code, name = data.get("query"), data.get("code"), data.get("name")
    query = " ".join(raw.split()) if isinstance(raw, str) else ""
    if not query or len(query) > trend.MAX_QUERY or not query.isprintable():
        return bad_request(f"티커나 회사 이름을 {trend.MAX_QUERY}자 안으로 적어 주세요.")
    # a stock picked from the suggestions: its code is what is looked up, its name is shown
    picked = isinstance(code, str) and trend.CODE.match(code.strip() or "-")
    name = " ".join(name.split())[:trend.MAX_QUERY] if picked and isinstance(name, str) else ""
    if name and not name.isprintable():
        name = ""
    member_id = member_of(request)["id"]
    waiting = [t for t in trend.list_for(family, member_id, limit=10) if t["status"] in ("queued", "running")]
    if len(waiting) >= 3:
        return json_error(429, "찾는 중인 종목이 3개 있어요. 하나가 끝나면 다시 찾아 주세요.")
    trend_id = trend.create(family, member_id, code.strip() if picked else query, name or None)
    return {"ok": True, "id": trend_id, "url": f"/stocks/ticker/{trend_id}"}


@router.get("/api/stocks/suggest")
def stocks_suggest(request: Request, q: str = ""):
    """Stocks for the ticker box as the member types (Naver's autocomplete through the server)."""
    q = " ".join(q.split())[:trend.MAX_QUERY]
    if not q:
        return {"items": []}
    try:
        return {"items": trend.suggest(q)}
    except Exception as exc:  # noqa: BLE001 - the box still takes what is typed
        log.info("stocks: suggest failed: %s", exc)
        return {"items": [], "error": "추천 종목을 불러오지 못했어요."}


@router.get("/api/stocks/trends/{trend_id}")
def stocks_trend_state(trend_id: int, request: Request, family=Depends(family_db)):
    row = trend.get(family, trend_id)
    if row is None or row["member_id"] != member_of(request)["id"]:
        return json_error(404, "그 동향을 찾을 수 없어요.")
    return {"status": row["status"], "progress": row["progress"], "error": row["error"]}


@router.post("/api/stocks/trends/{trend_id}/delete")
def stocks_trend_delete(trend_id: int, request: Request, family=Depends(family_db)):
    """찾아본 종목 지우기: the member's own trend, whatever its state (a running one stops)."""
    if not trend.delete(family, member_of(request)["id"], trend_id):
        return json_error(404, "그 동향을 찾을 수 없어요.")
    return {"ok": True}


APP.report = report.build
registry.add_worker(trend.start_worker)
