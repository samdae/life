import pytest

from life.core import config
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget, LLMError, LLMOutputError, LLMQuotaError
from life.apps.benefits.pipeline.extract import extract_pending


def resp(*items):
    return {"extract": {"items": list(items), "notes": ""}}


def test_extracts_and_marks_sections(policy_conn, mk_doc, extracted):
    doc, sec, _ = mk_doc(meta={"basis": "previous_year", "tax_year": 2025})
    fp = FakeProvider(resp(extracted()))
    b = Budget(5)
    stats = extract_pending(policy_conn, fp, budget=b)
    assert stats == {"sections": 1, "items_new": 1, "items_updated": 0, "errors": 0, "stopped": None,
                     "skipped_reference": 0, "skipped_seen": 0, "partial": 0, "deferred": 0}
    assert b.used == 1
    assert policy_repo.get_section(policy_conn, sec["id"])["status"] == "extracted"
    assert policy_repo.get_document(policy_conn, doc["id"])["status"] == "extracted"
    call = fp.calls[0]
    assert call["tier"] == "normal"
    assert "2025년 귀속 자료 (전년도 기준)" in call["prompt"]
    assert "세금" in call["prompt"] and "국세청" in call["prompt"] and "2026-11-01" in call["prompt"]
    assert "월세 세액공제 안내" in call["prompt"]


def test_missing_values_rendered_unknown(policy_conn, mk_doc, extracted):
    doc, sec, _ = mk_doc(published_at=None)
    policy_conn.execute("UPDATE sections SET heading=NULL WHERE id=?", (sec["id"],))
    policy_conn.execute("UPDATE documents SET publisher=NULL WHERE id=?", (doc["id"],))
    policy_conn.commit()
    fp = FakeProvider(resp())
    extract_pending(policy_conn, fp, budget=Budget(5))
    assert fp.calls[0]["prompt"].count("미상") >= 3
    assert "현행" in fp.calls[0]["prompt"]


def test_empty_or_missing_text_skipped_without_call(policy_conn, mk_doc):
    _, sec1, _ = mk_doc(text="   \n")
    _, sec2, _ = mk_doc(url="https://x/2")
    config.data_path(sec2["text_path"]).unlink()
    fp = FakeProvider()
    b = Budget(5)
    stats = extract_pending(policy_conn, fp, budget=b)
    assert fp.calls == [] and b.used == 0 and stats["sections"] == 0
    assert policy_repo.get_section(policy_conn, sec1["id"])["status"] == "skipped"
    assert policy_repo.get_section(policy_conn, sec2["id"])["status"] == "skipped"


def test_output_error_marks_error_and_continues(policy_conn, mk_doc, extracted):
    _, s1, _ = mk_doc()
    _, s2, _ = mk_doc(url="https://x/2")
    fp = FakeProvider({"extract": [LLMOutputError("bad json"), {"items": [extracted()], "notes": ""}]})
    stats = extract_pending(policy_conn, fp, budget=Budget(5))
    assert stats["errors"] == 1 and stats["sections"] == 1 and stats["stopped"] is None
    assert policy_repo.get_section(policy_conn, s1["id"])["status"] == "error"
    assert "bad json" in policy_repo.get_section(policy_conn, s1["id"])["status_detail"]
    assert policy_repo.get_section(policy_conn, s2["id"])["status"] == "extracted"


@pytest.mark.parametrize("exc,label", [(LLMQuotaError("limit"), "quota"), (LLMError("down"), "llm_error")])
def test_stop_leaves_section_pending(policy_conn, mk_doc, exc, label):
    _, s1, _ = mk_doc()
    _, s2, _ = mk_doc(url="https://x/2")
    fp = FakeProvider({"extract": exc})
    stats = extract_pending(policy_conn, fp, budget=Budget(5))
    assert stats["stopped"] == label and len(fp.calls) == 1
    assert policy_repo.get_section(policy_conn, s1["id"])["status"] == "pending"
    assert policy_repo.get_section(policy_conn, s2["id"])["status"] == "pending"


def test_resolve_llm_error_stops_with_nothing_applied(policy_conn, mk_doc, extracted):
    _, s1, _ = mk_doc()
    fp = FakeProvider({"extract": resp(extracted())["extract"]})
    extract_pending(policy_conn, fp, budget=Budget(5))
    _, s2, _ = mk_doc(url="https://x/2", source_key="press", kind="board")
    fp = FakeProvider({"extract": resp(extracted(status="예고"))["extract"], "resolve": LLMError("down")})
    stats = extract_pending(policy_conn, fp, budget=Budget(5))
    assert stats["stopped"] == "llm_error"
    assert policy_repo.get_section(policy_conn, s2["id"])["status"] == "pending"
    assert len(policy_repo.list_items(policy_conn, statuses=None)) == 1


def test_budget_stop_and_limit(policy_conn, mk_doc, extracted):
    _, s1, _ = mk_doc()
    _, s2, _ = mk_doc(url="https://x/2")
    fp = FakeProvider(resp())
    stats = extract_pending(policy_conn, fp, budget=Budget(1))
    assert stats["stopped"] == "budget" and stats["sections"] == 1
    assert policy_repo.get_section(policy_conn, s2["id"])["status"] == "pending"
    fp = FakeProvider(resp())
    stats = extract_pending(policy_conn, fp, budget=Budget(5), limit=1)
    assert stats["sections"] == 1 and len(fp.calls) == 1


def test_reference_material_is_read_before_news(policy_conn, mk_doc):
    _, board, _ = mk_doc(url="https://x/board", source_key="press", kind="board")
    _, page, _ = mk_doc(url="https://x/page", source_key="guide", kind="page")
    _, file, _ = mk_doc(url="https://x/file", source_key="booklet", kind="file", title="책자")
    fp = FakeProvider(resp())
    extract_pending(policy_conn, fp, budget=Budget(5), limit=2)
    assert "책자" in fp.calls[0]["prompt"]
    assert policy_repo.get_section(policy_conn, file["id"])["status"] == "extracted"
    assert policy_repo.get_section(policy_conn, page["id"])["status"] == "extracted"
    assert policy_repo.get_section(policy_conn, board["id"])["status"] == "pending"


def test_only_the_named_document(policy_conn, mk_doc):
    _, s1, _ = mk_doc()
    doc2, s2, _ = mk_doc(url="https://x/2")
    stats = extract_pending(policy_conn, FakeProvider(resp()), budget=Budget(5), document_id=doc2["id"])
    assert stats["sections"] == 1
    assert policy_repo.get_section(policy_conn, s1["id"])["status"] == "pending"
    assert policy_repo.get_section(policy_conn, s2["id"])["status"] == "extracted"


def test_superseded_document_is_not_read(policy_conn, mk_doc):
    _, old, _ = mk_doc(url="https://x/same")
    _, new, _ = mk_doc(url="https://x/same")  # the same URL again: the first row is superseded
    fp = FakeProvider(resp())
    b = Budget(5)
    extract_pending(policy_conn, fp, budget=b)
    assert len(fp.calls) == 1 and b.used == 1
    assert policy_repo.get_section(policy_conn, old["id"])["status"] == "skipped"
    assert policy_repo.get_section(policy_conn, new["id"])["status"] == "extracted"
