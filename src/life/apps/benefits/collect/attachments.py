"""The attachments of a page or post: which of its links are files worth keeping (the source's patterns, one
format of each file, a limit), downloaded once.

docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from urllib.parse import urlsplit

from life.apps.benefits.collect.fetched import Fetched, classify, response_filename, split_ext
from life.core.http import FetchError, PoliteClient

log = logging.getLogger("life.collect.attachments")

FORMAT_PREFERENCE = ("pdf", "hwpx", "hwp")
DEFAULT_MAX_ATTACHMENTS = 10


def _matches_any(patterns: list[str], *haystacks: str) -> bool:
    return any(re.search(p, h) for p in patterns for h in haystacks if h)


def fetch_attachments(
    client: PoliteClient,
    links: list[tuple[str, str]],
    *,
    referer: str,
    cfg: dict,
    publisher: str | None,
    published_at: str | None,
    skipped: list[dict],
    is_known: Callable[[str], bool] | None = None,
) -> list[Fetched]:
    """Download the attachments among `links` after filtering, de-duplicating and choosing formats.

    A file whose URL is already stored is not downloaded again: these sites give a replaced
    file a new download URL, and fetching tens of megabytes every day to compare hashes would
    be a burden on them for nothing.
    """
    patterns = list(cfg.get("attachment_patterns") or [])
    excludes = list(cfg.get("attachment_exclude") or [])
    href_filter = cfg.get("attachment_href")  # links must also match this regex on the URL
    limit = int(cfg.get("max_attachments") or DEFAULT_MAX_ATTACHMENTS)

    candidates: list[dict] = []
    seen_urls: set[str] = set()
    for url, text in links:
        if href_filter and not re.search(href_filter, url):
            continue
        if patterns and not _matches_any(patterns, url, text):
            continue
        if excludes and _matches_any(excludes, url, text):
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        stem, ext = split_ext(text) if text else ("", None)
        if ext is None:
            _, ext = split_ext(urlsplit(url).path.rsplit("/", 1)[-1])
        candidates.append({"url": url, "text": text, "stem": stem or text, "ext": ext})

    # The same file offered in several formats: keep one (PDF, then HWPX, then HWP).
    best: dict[str, dict] = {}
    for cand in candidates:
        if cand["ext"] not in FORMAT_PREFERENCE:
            continue
        current = best.get(cand["stem"])
        if current is None or FORMAT_PREFERENCE.index(cand["ext"]) < FORMAT_PREFERENCE.index(current["ext"]):
            best[cand["stem"]] = cand
    chosen = []
    for cand in candidates:
        if cand["ext"] in FORMAT_PREFERENCE:
            if best[cand["stem"]] is not cand:
                continue
        elif cand["ext"] not in (None, "zip"):
            skipped.append({"title": cand["stem"], "reason": f"지원하지 않는 형식(.{cand['ext']})"})
            continue
        chosen.append(cand)

    attachments: list[Fetched] = []
    for cand in chosen[:limit]:
        if is_known is not None and is_known(cand["url"]):
            continue
        try:
            response = client.get(cand["url"], referer=referer)
        except FetchError as exc:
            status = getattr(exc, "status", None)
            if status is not None and 400 <= status < 500:
                log.warning("attachment skipped (%s): %s", exc, cand["url"])
                skipped.append({"title": cand["stem"], "reason": "내려받을 수 없음"})
                continue
            raise
        classified = classify(response.content, response.headers.get("content-type"))
        if classified is not None and classified[0] == "html":
            classified = None  # a web page behind a link is not an attachment
        if classified is None:
            log.warning("attachment has no usable format: %s", cand["url"])
            skipped.append({"title": cand["stem"], "reason": "읽을 수 있는 형식이 아님"})
            continue
        fmt, data = classified
        title = cand["stem"]
        if not title:
            name = response_filename(response)
            title = split_ext(name)[0] if name else cand["url"]
        attachments.append(
            Fetched(
                url=cand["url"],
                title=title,
                format=fmt,
                content=data,
                publisher=publisher,
                published_at=published_at,
            )
        )
    for cand in chosen[limit:]:
        skipped.append({"title": cand["stem"], "reason": "첨부 수 제한"})
    return attachments
