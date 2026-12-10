"""Collection run: discover, store raw bytes, insert documents. docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence

from life.core import config
from life.apps.benefits.collect.adapters import discover
from life.apps.benefits.collect.fetched import Fetched
from life.core.http import PoliteClient
from life.apps.benefits.collect.parse import html_to_text
from life.apps.benefits.repo import policy as policy_repo

log = logging.getLogger("life.collect.run")


def content_hash_for(fetched: Fetched, selectors: Sequence[str] = ()) -> str:
    """sha256 hex. For HTML it covers the extracted main text, not the raw bytes, because pages
    carry noise (view counters, tokens, timestamps) that changes on every request."""
    if fetched.format == "html":
        text = html_to_text(fetched.content, selectors=selectors)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    return hashlib.sha256(fetched.content).hexdigest()


def _store_raw(source_key: str, content_hash: str, fmt: str, content: bytes) -> str:
    rel = f"raw/{source_key}/{content_hash[:2]}/{content_hash}.{fmt}"
    path = config.data_path(rel)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(content)
        tmp.replace(path)
    return rel


def _store(conn, source: dict, fetched: Fetched, selectors: Sequence[str], stats: dict,
           parent_id: int | None = None) -> None:
    digest = content_hash_for(fetched, selectors)
    existing = policy_repo.find_document(conn, fetched.url, digest)
    if existing is not None:
        stats["unchanged"] += 1
        doc_id = existing["id"]
    else:
        rel = _store_raw(source["key"], digest, fetched.format, fetched.content)
        doc_id = policy_repo.insert_document(
            conn,
            source_id=source["id"],
            url=fetched.url,
            title=fetched.title,
            format=fetched.format,
            content_hash=digest,
            raw_path=rel,
            publisher=fetched.publisher,
            published_at=fetched.published_at,
            parent_id=parent_id,
            meta=fetched.meta,
        )
        stats["new_documents"] += 1
    for child in fetched.children:
        _store(conn, source, child, (), stats, parent_id=doc_id)


def collect_all(conn, *, only: Sequence[str] | None = None, client: PoliteClient | None = None) -> dict:
    stats: dict = {"sources": 0, "new_documents": 0, "unchanged": 0, "errors": []}
    if only:
        wanted = set(only)
        sources = [s for s in policy_repo.list_sources(conn, enabled_only=False) if s["key"] in wanted]
        for key in sorted(wanted - {s["key"] for s in sources}):
            stats["errors"].append({"source": key, "error": "알 수 없는 소스입니다."})
    else:
        sources = policy_repo.list_sources(conn, enabled_only=True)
    if not sources:
        return stats

    own_client = client is None
    client = client or PoliteClient()
    try:
        for source in sources:
            stats["sources"] += 1
            selectors = list((source.get("config") or {}).get("selectors") or [])
            try:
                if (source.get("config") or {}).get("adapter") == "gov24":
                    from life.apps.benefits.collect import gov24

                    try:
                        stats.setdefault("catalog", {})[source["key"]] = gov24.sync(conn, source, client)
                    except gov24.NoKey as exc:
                        # Not a failure of the source: the owner has not set the key up yet.
                        stats.setdefault("notices", []).append({"source": source["key"], "notice": str(exc)})
                        policy_repo.mark_source_checked(conn, source["id"], error=str(exc))
                    else:
                        policy_repo.mark_source_checked(conn, source["id"])
                    continue
                for fetched in discover(
                    source, client, is_known=lambda url: policy_repo.url_is_known(conn, url)
                ):
                    _store(conn, source, fetched, selectors, stats)
            except Exception as exc:  # one failing source must not stop the others
                log.exception("source %s failed", source["key"])
                message = f"{type(exc).__name__}: {exc}"[:500]
                stats["errors"].append({"source": source["key"], "error": message})
                policy_repo.mark_source_checked(conn, source["id"], error=message)
            else:
                policy_repo.mark_source_checked(conn, source["id"])
    finally:
        if own_client:
            client.close()
    return stats
