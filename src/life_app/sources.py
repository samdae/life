"""Ready-made sources for app code (ctx.sources) and for life itself. docs/impl/21-tools-toolkit.md
(the design: docs/APP_CONTAINER.md 4.2 "출처 도우미")."""

from __future__ import annotations

import logging
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

log = logging.getLogger("life.toolkit")

UA = "Mozilla/5.0 (life personal app)"
LANGS = {"ko": {"hl": "ko", "gl": "KR", "ceid": "KR:ko"}, "en": {"hl": "en-US", "gl": "US", "ceid": "US:en"}}


def fetch(url: str, timeout: int = 15) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def google_news(query: str, *, days: int = 7, lang: str = "ko", limit: int = 20,
                get: Callable[[str], bytes] = fetch) -> list[dict]:
    """Google News search (RSS), newest first: [{title, source, url, published_at}]. Empty on failure."""
    params = {"q": f"{query} when:{max(1, int(days))}d", **LANGS.get(lang, LANGS["ko"])}
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)
    try:
        root = ET.fromstring(get(url))
    except Exception as exc:  # noqa: BLE001 - a source that fails gives nothing, never an error
        log.info("google news failed for %r: %s", query, exc)
        return []
    since = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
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
        if when is not None and when < since:
            continue
        rows.append({"title": title[:300], "source": source, "url": (item.findtext("link") or "").strip(),
                     "published_at": when.isoformat() if when else "", "_when": when})
    rows.sort(key=lambda r: r["_when"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    for r in rows:
        r.pop("_when")
    return rows[:limit]
