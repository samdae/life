"""Shared helpers for the pipeline tests (fixtures returning factories)."""

from __future__ import annotations

import copy
import itertools

import pytest

SECTION_TEXT = (
    "월세 세액공제 안내\n"
    "총급여 8,000만원 이하 무주택 세대주는 월세액의 15%를 세액공제 받을 수 있습니다.\n"
    "연말정산 때 임대차계약서 사본과 현금영수증을 제출해야 합니다.\n"
)


def make_extracted(**over) -> dict:
    item = {
        "title": "월세 세액공제", "aliases": [], "kind": "rule",
        "summary": "무주택 세대주의 월세액 일부를 공제한다.", "audience": "무주택 세대주",
        "status": "시행중", "confirmed": True, "effective_from": None, "effective_to": None,
        "tax_year": 2026,
        "conditions": [{
            "field": "total_salary", "op": "le", "value_json": "80000000",
            "text": "총급여 8천만원 이하", "hard": True,
            "quote": "총급여 8,000만원 이하 무주택 세대주는"}],
        "benefit": {"text": "월세액의 15% 세액공제", "rate_text": "15%", "limit_text": None,
                    "quote": "월세액의 15%를 세액공제"},
        "actions": [{"text": "임대차계약서 제출", "due": "2026-12-31", "due_text": None,
                     "documents": ["임대차계약서 사본"], "quote": "임대차계약서 사본과 현금영수증을 제출"}],
        "changes": [], "source_note": None,
    }
    item.update(over)
    return item


@pytest.fixture
def extracted():
    return make_extracted


@pytest.fixture
def mk_doc(policy_conn, life_home):
    """Factory: a source (reused by key), a document and one section with a text file."""
    from life.core import config
    from life.apps.benefits.repo import policy as policy_repo

    counter = itertools.count(1)

    def make(url="https://x/a", source_key="s1", kind="page", domain="tax", meta=None,
             published_at="2026-11-01", text=None, title="문서", fmt="html"):
        n = next(counter)
        if text is None:
            # Every document says it in its own lines: the extraction skips lines it has
            # already read in another document (pipeline/gate.py).
            text = SECTION_TEXT.replace("\n", f" (문서 {n})\n")
        sid = policy_repo.upsert_source(policy_conn, key=source_key, name=source_key, domain=domain,
                                        kind=kind, url="https://x/", config={})
        did = policy_repo.insert_document(
            policy_conn, source_id=sid, url=url, title=title, format=fmt,
            content_hash=f"h{n}", raw_path=f"raw/{n}", publisher="국세청",
            published_at=published_at, meta=meta or {})
        rel = f"text/{did}/0001.txt"
        path = config.data_path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        sec_ids = policy_repo.replace_sections(
            policy_conn, did, [{"seq": 1, "heading": "h", "text_path": rel, "text_chars": len(text)}])
        return (policy_repo.get_document(policy_conn, did),
                policy_repo.get_section(policy_conn, sec_ids[0]), text)

    return make


@pytest.fixture
def budget():
    from life.core.llm.provider import Budget

    return Budget(50)


@pytest.fixture
def put_item(policy_conn, mk_doc):
    """Insert an item through upsert_extracted without any LLM call."""
    from life.core.llm.fake import FakeProvider
    from life.core.llm.provider import Budget
    from life.apps.benefits.pipeline.upsert import upsert_extracted

    def put(item=None, **doc_kwargs):
        doc, sec, text = mk_doc(**doc_kwargs)
        item = item or make_extracted()
        upsert_extracted(policy_conn, FakeProvider(), [copy.deepcopy(item)], document=doc,
                         section=sec, section_text=text, domain="tax", budget=Budget(5))
        from life.apps.benefits.repo import policy as policy_repo
        return policy_repo.list_items(policy_conn, statuses=None)[-1]

    return put
