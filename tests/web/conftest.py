"""Shared helpers for the web tests."""

from __future__ import annotations

import pytest

PASSWORD = "correct horse battery"
XLIFE = {"X-Life": "1"}


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    from life.core import auth

    auth.reset_rate_limit()
    yield
    auth.reset_rate_limit()


@pytest.fixture
def password_set(life_home, me_conn):
    from life.core import auth

    auth.set_password(me_conn, PASSWORD)
    return PASSWORD


@pytest.fixture
def raw_client(life_home):
    """A client without a session and without a password set."""
    from fastapi.testclient import TestClient

    from life.web.app import create_app

    with TestClient(create_app()) as client:
        yield client


@pytest.fixture
def anon_client(password_set):
    """A client without a session; the password exists."""
    from fastapi.testclient import TestClient

    from life.web.app import create_app

    with TestClient(create_app()) as client:
        yield client


@pytest.fixture
def client(anon_client, password_set):
    """A logged-in client."""
    response = anon_client.post("/login", data={"password": password_set}, follow_redirects=False)
    assert response.status_code == 303
    return anon_client


@pytest.fixture
def seeded(policy_conn):
    """One item with a base, an amendment, evidence, sources and two versions."""
    from life.apps.benefits.repo import policy as repo

    source_id = repo.upsert_source(policy_conn, key="t.guide", name="안내", domain="tax",
                                   kind="page", url="https://example.test/guide")
    doc_id = repo.insert_document(policy_conn, source_id=source_id,
                                  url="https://example.test/guide", title="연말정산 안내",
                                  format="html", content_hash="h1", raw_path="raw/x.html",
                                  publisher="국세청", published_at="2026-11-01")
    amend_doc = repo.insert_document(policy_conn, source_id=source_id,
                                     url="https://example.test/press", title="개정안 보도자료",
                                     format="html", content_hash="h2", raw_path="raw/y.html")
    body = {
        "audience": "월세로 사는 근로자",
        "conditions": [
            {"field": "pays_monthly_rent", "op": "is_true", "value_json": None,
             "text": "월세로 거주할 것", "hard": True, "quote": "월세", "quote_verified": True},
            {"field": None, "op": "text", "value_json": None, "text": "전입신고를 마칠 것",
             "hard": False, "quote": "전입", "quote_verified": False},
        ],
        "benefit": {"text": "월세의 15%를 공제", "rate_text": "15%", "limit_text": "연 1,000만원",
                    "quote": "15%", "quote_verified": True},
        "actions": [{"text": "임대차계약서 사본 제출", "due": "2026-12-31", "due_text": None,
                     "documents": ["임대차계약서", "주민등록등본"], "quote": "제출",
                     "quote_verified": True}],
        "changes": [{"text": "공제율이 오릅니다", "effective_from": "2027-01-01", "quote": "오릅니다",
                     "quote_verified": True}],
        "source_note": "3쪽",
        "base": {"document_id": doc_id, "section_id": None, "source_id": source_id,
                 "doc_url": "https://example.test/guide", "as_of": "2026-11-01"},
        "amendments": [
            {"document_id": amend_doc, "as_of": "2026-11-20", "doc_title": "개정안 보도자료",
             "doc_url": "https://example.test/press", "change_summary": "한도가 늘어납니다",
             "confirmed": False},
            {"document_id": amend_doc, "as_of": "2026-12-01", "doc_title": "두번째 보도자료",
             "doc_url": "javascript:alert(1)", "change_summary": "시행일이 앞당겨집니다",
             "confirmed": True},
        ],
    }
    item_id = repo.insert_item(
        policy_conn, key="tax.월세액-세액공제", domain="tax", kind="rule", title="월세액 세액공제",
        aliases=[], summary="월세를 내는 근로자에게 세액공제를 줍니다.", status="시행중",
        confirmed=True, effective_from="2026-01-01", effective_to=None, tax_year=2026,
        basis_note="2025년 귀속 자료 기준입니다. 올해 개정 여부는 확인이 필요합니다.",
        as_of="2026-11-01", body=body, document_id=doc_id, section_id=None)
    repo.update_item(
        policy_conn, item_id, title="월세액 세액공제", aliases=[],
        summary="월세를 내는 근로자에게 세액공제를 줍니다.", kind="rule", status="시행중",
        confirmed=True, effective_from="2026-01-01", effective_to=None, tax_year=2026,
        basis_note=None, as_of="2026-11-01", body=body, document_id=doc_id, section_id=None,
        change_summary="한도 정보가 보강됐어요")
    repo.add_evidence(policy_conn, item_id, 2, [
        {"field": "benefit", "claim": "월세의 15%를 공제", "quote": "월세액의 100분의 15",
         "document_id": doc_id, "section_id": None, "verified": True},
        {"field": "conditions[1]", "claim": "전입신고를 마칠 것", "quote": "전입신고",
         "document_id": doc_id, "section_id": None, "verified": False},
    ])
    return {"item_id": item_id, "doc_id": doc_id}


def make_entry(item_id: int, **overrides) -> dict:
    entry = {
        "item_id": item_id, "item_key": f"tax.k{item_id}", "title": "월세액 세액공제",
        "headline": "월세 세액공제를 신청하세요", "why": "월세로 거주 중이라 해당돼요",
        "verdict": "해당", "status": "시행중", "confirmed": True, "importance": 1, "due": None,
        "unverified": False, "todo": [], "change_summary": None, "basis_note": None,
        "stale": False, "item_version": 1,
    }
    entry.update(overrides)
    return entry


@pytest.fixture
def seeded_briefing(me_conn, seeded):
    """A daily briefing for today with entries in several sections."""
    from life.core.config import today_local
    from life.apps.benefits.repo import member as benefit_repo

    from datetime import timedelta

    today = today_local()
    item_id = seeded["item_id"]
    due = (today + timedelta(days=5)).isoformat()
    body = {
        "day": today.isoformat(), "generated_at": "2026-12-02T22:30:00Z", "notify_count": 3,
        "open_questions": 2,
        "sections": [
            {"id": "urgent", "title": "기한이 가까운 것", "entries": [
                make_entry(item_id, due=due, todo=[
                    {"text": "계약서를 제출하세요", "due": due, "documents": ["임대차계약서"],
                     "unverified": True}])]},
            {"id": "new", "title": "새로 해당되는 것", "entries": [
                make_entry(201, headline="새 제도 안내", title="새 제도", confirmed=False,
                           basis_note="전년도 자료")]},
            {"id": "changed", "title": "바뀐 것", "entries": [
                make_entry(202, headline="바뀐 제도", title="바뀐 제도",
                           change_summary="한도가 늘었어요", stale=True)]},
            {"id": "uncertain", "title": "해당 여부가 불확실한 것", "entries": [
                make_entry(203, headline="불확실한 제도", verdict="불확실", unverified=True)]},
            {"id": "ongoing", "title": "계속 해당되는 것", "entries": []},
        ],
    }
    briefing_id = benefit_repo.save_briefing(me_conn, day=today.isoformat(), kind="daily",
                                        title=f"{today.month}월 {today.day}일 브리핑", body=body,
                                        entry_count=4, notify_count=3)
    return {"id": briefing_id, "item_id": item_id, "due": due}
