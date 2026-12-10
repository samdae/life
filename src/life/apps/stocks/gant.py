"""GANT v4's public column reads on this PC (TradingAgents-V4, `/v4/data/columns`).

life does not copy the columns: every page reads GANT, so what life shows is what GANT's public
viewer shows (its license and projection rules included). A search (`q`) goes through GANT's
semantic search and comes back in order of relevance. docs/impl/35-apps-stocks.md
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from life.core.config import settings

COLUMNS = "/v4/data/columns"
PAGE_SIZE = 20
POST_ID = re.compile(r"^[1-9]\d{0,17}$")
TAG_KEY = re.compile(r"^[\w]{1,48}$")
DAY = re.compile(r"^\d{4}-\d\d-\d\d$")
TIMEOUT = 20


class GantUnavailable(Exception):
    """GANT's viewer did not answer (not running, or an error)."""


def _get(path: str, params: dict | None = None) -> Any:
    url = settings().gant_url.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise GantUnavailable(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise GantUnavailable(str(exc)) from exc


def daily(day: str = "") -> dict:
    """{day, total, posts}: every column of one publishing day (the latest when day is empty),
    each with its summary, takeaway (GANT 해석) and watch (다음에 확인할 점)."""
    data = _get(COLUMNS, {"day": day} if DAY.match(day or "") else {"daily": "1"})
    return data or {"day": day, "total": 0, "posts": []}


def search(q: str = "", tag: str = "", page: int = 1, limit: int = PAGE_SIZE, offset: int | None = None) -> dict:
    """{total, offset, limit, tag, posts}: the archive, by relevance for q, newest first otherwise.
    offset, when given, stands for page (the daily view's short archive starts after the day's posts)."""
    params = {"offset": str(max(0, offset if offset is not None else (page - 1) * limit)), "limit": str(limit)}
    if q.strip():
        params["q"] = q.strip()[:160]
    if tag and TAG_KEY.match(tag):
        params["tag"] = tag
    data = _get(COLUMNS, params)
    return data or {"total": 0, "offset": 0, "limit": limit, "tag": None, "posts": []}


RELATED_GROUPS = (
    ("이 글의 질문에 답하는 과거 컬럼", lambda p: (p.get("verification") or {}).get("direction") == "outgoing"),
    ("이 글을 근거로 읽는 후속 컬럼", lambda p: (p.get("verification") or {}).get("direction") == "incoming"),
    ("자료를 비교한 컬럼", lambda p: not p.get("verification") and p.get("kind") == "근거 비교"),
    ("원문 인용으로 연결된 컬럼", lambda p: not p.get("verification") and p.get("kind") != "근거 비교"),
)


def related_groups(neighbors: list[dict]) -> list[dict]:
    """함께 읽기, grouped as GANT's viewer groups it: [{title, posts}], empty groups left out."""
    groups = []
    for title, belongs in RELATED_GROUPS:
        posts = [p for p in neighbors if isinstance(p, dict) and belongs(p)]
        if posts:
            groups.append({"title": title, "posts": posts})
    return groups


def column(post_id: str) -> dict | None:
    """One column with its comment, tags, series and related columns; None when GANT has none."""
    if not POST_ID.match(str(post_id)):
        return None
    return _get(f"{COLUMNS}/{urllib.parse.quote(str(post_id))}")
