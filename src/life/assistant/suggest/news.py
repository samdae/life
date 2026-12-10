"""먼저 말 거는 비서: news on what the member cares about (kind interest_news, 관심 소식).

The member's strongest interests (found in their chats, repo.interests) are looked up in Google
News; the freshest article of each is a candidate.

docs/impl/43-assistant-suggest.md
"""

from __future__ import annotations

import logging
from datetime import date

from life.assistant.suggest import repo, util

log = logging.getLogger("life.pipeline")

NEWS_STRENGTH = 0.6  # interests this strong get news looked up
NEWS_TOPICS = 3
NEWS_DAYS = 2


def fetch(query: str, days: int) -> list[dict]:
    """Articles on a query from the last `days` days: [{title, source, url}]. The network is here."""
    from life.tools.toolkit import sources

    return sources.google_news(query, days=days, limit=5)


def interest_news(conn, today: date) -> list[dict]:
    """News on the member's strongest interests (found in their chats): the freshest article per
    interest, one item each (topic news:<interest>, so a dismissed interest stays quiet 30 days)."""
    out = []
    for i in [i for i in repo.interests(conn) if i["strength"] >= NEWS_STRENGTH][:NEWS_TOPICS]:
        try:
            found = fetch(i["topic"], NEWS_DAYS)
        except Exception as exc:  # noqa: BLE001 - no news today is fine
            log.info("nudge: news for %r failed: %s", i["topic"], exc)
            continue
        found = [a for a in found if a.get("title") and a.get("url")]
        if not found:
            continue
        a = found[0]
        out.append({"kind": "interest_news", "topic": f"news:{i['topic']}", "url": a["url"],
                    "title": util.clip(a["title"], 60),
                    "body": f"'{i['topic']}' 새 소식이에요" + (f" ({a['source']})" if a.get("source") else "")
                            + (f" 외 {len(found) - 1}건" if len(found) > 1 else "") + ".",
                    # only the article 열기 opens: given three titles, the model wrote about another
                    # one than the link (2026-12-10)
                    "facts": f"관심사 '{i['topic']}'(\"{util.clip(i['quote'], 40)}\") 최근 뉴스(열기를 누르면 "
                             f"여는 기사): {util.clip(a['title'], 60)}"
                             + (f" · 같은 주제 기사 {len(found) - 1}건 더" if len(found) > 1 else ""),
                    "score": round(0.5 + 0.2 * i["strength"], 2)})
    return out
