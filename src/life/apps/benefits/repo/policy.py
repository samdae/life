"""policy.db under one name: `policy_repo.get_item(...)` is how the rest of life reads and writes the policy
database. The functions themselves are kept by what they store: documents.py (sources, documents, sections, the
lines already read), items.py (items, versions, evidence, item sources), catalog_entries.py (정부24 services).
A new function goes into one of those and is named here.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

from life.apps.benefits.repo.catalog_entries import (
    count_catalog_entries, get_catalog_entry_for_item, gone_catalog_entries_with_items, link_catalog_item,
    list_catalog_entries, sync_catalog_entries,
)
from life.apps.benefits.repo.documents import (
    add_seen_lines, disable_sources_except, find_document, get_document, get_section, get_source,
    insert_document, latest_document_for_url, list_documents, list_sections, list_sources, mark_source_checked,
    refresh_document_extraction_status, replace_sections, seen_line_hashes, set_document_meta,
    set_document_status, set_document_text, set_section_status, upsert_source, url_is_known,
)
from life.apps.benefits.repo.items import (
    add_evidence, CURRENT_STATUSES, end_item, get_item, get_item_by_key, insert_item, list_evidence,
    list_item_sources, list_items, list_versions, search_items, touch_item_verified, unique_item_key,
    update_item,
)

__all__ = [
    "add_evidence", "add_seen_lines", "count_catalog_entries", "CURRENT_STATUSES", "disable_sources_except",
    "end_item", "find_document", "get_catalog_entry_for_item", "get_document", "get_item", "get_item_by_key",
    "get_section", "get_source", "gone_catalog_entries_with_items", "insert_document", "insert_item",
    "latest_document_for_url", "link_catalog_item", "list_catalog_entries", "list_documents", "list_evidence",
    "list_item_sources", "list_items", "list_sections", "list_sources", "list_versions", "mark_source_checked",
    "refresh_document_extraction_status", "replace_sections", "search_items", "seen_line_hashes",
    "set_document_meta", "set_document_status", "set_document_text", "set_section_status",
    "sync_catalog_entries", "touch_item_verified", "unique_item_key", "update_item", "upsert_source",
    "url_is_known",
]
