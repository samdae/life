from datetime import date

import pytest

from life.core import config
from life.apps.benefits.collect.parse import cycle_tax_year, parse_pending, target_tax_year
from life.apps.benefits.repo import policy as policy_repo


@pytest.fixture
def source_id(policy_conn):
    return policy_repo.upsert_source(
        policy_conn, key="t.src", name="테스트", domain="tax", kind="page", url="https://x/",
        config={"adapter": "page", "selectors": ["#main"]},
    )


@pytest.fixture
def add_doc(policy_conn, source_id):
    counter = [0]

    def add(fmt, data, *, title="문서", parent_id=None, url=None):
        counter[0] += 1
        digest = f"{counter[0]:064x}"
        rel = f"raw/t.src/{digest[:2]}/{digest}.{fmt}"
        path = config.data_path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return policy_repo.insert_document(
            policy_conn, source_id=source_id, url=url or f"https://x/{counter[0]}", title=title,
            format=fmt, content_hash=digest, raw_path=rel, parent_id=parent_id,
        )

    return add


LONG = "연말정산 문단입니다. " * 30  # 300+ characters


def test_html_document_is_parsed_with_source_selectors(policy_conn, add_doc):
    html = f"<body><nav>메뉴</nav><div id='main'><h2>월세 안내</h2><p>{LONG}</p></div><p>밖의 글</p></body>"
    doc_id = add_doc("html", html.encode("utf-8"))
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 0, "errors": 0}
    doc = policy_repo.get_document(policy_conn, doc_id)
    assert doc["status"] == "parsed"
    assert doc["text_path"] == f"text/{doc_id}.txt"
    text = config.data_path(doc["text_path"]).read_text(encoding="utf-8")
    assert text.startswith("월세 안내") and "밖의 글" not in text and "메뉴" not in text
    assert doc["text_chars"] == len(text)
    [section] = policy_repo.list_sections(policy_conn, document_id=doc_id)
    assert section["seq"] == 1 and section["heading"] == "월세 안내"
    assert section["text_path"] == f"text/{doc_id}/0001.txt"
    assert section["status"] == "pending"
    assert config.data_path(section["text_path"]).read_text(encoding="utf-8") == text
    assert section["text_chars"] == len(text)


def test_text_files_use_lf_line_endings(policy_conn, add_doc):
    doc_id = add_doc("html", f"<div id='main'><p>첫 줄</p><p>{LONG}</p></div>".encode("utf-8"))
    parse_pending(policy_conn)
    raw = config.data_path(f"text/{doc_id}.txt").read_bytes()
    assert b"\r" not in raw and b"\n" in raw


def test_pdf_and_hwpx_documents(policy_conn, add_doc, pdf_factory, hwpx_factory):
    pdf_id = add_doc("pdf", pdf_factory(["x" * 150 + " page one", "y" * 150 + " page two"]))
    hwpx_id = add_doc("hwpx", hwpx_factory([[LONG], ["둘째 구역 내용입니다."]]))
    assert parse_pending(policy_conn) == {"parsed": 2, "skipped": 0, "errors": 0}
    pdf_text = config.data_path(policy_repo.get_document(policy_conn, pdf_id)["text_path"]).read_text(encoding="utf-8")
    assert "[p.1]" in pdf_text and "\n\n[p.2]\n" in pdf_text
    hwpx_text = config.data_path(policy_repo.get_document(policy_conn, hwpx_id)["text_path"]).read_text(encoding="utf-8")
    assert "둘째 구역 내용입니다." in hwpx_text


def test_sections_follow_section_chars_setting(policy_conn, add_doc, monkeypatch):
    monkeypatch.setenv("LIFE_SECTION_CHARS", "500")
    paragraphs = "".join(f"<p>문단 {i}. {'가나다라 ' * 20}</p>" for i in range(24))
    doc_id = add_doc("html", f"<div id='main'>{paragraphs}</div>".encode("utf-8"))
    parse_pending(policy_conn)
    sections = policy_repo.list_sections(policy_conn, document_id=doc_id)
    assert len(sections) > 3
    assert [s["seq"] for s in sections] == list(range(1, len(sections) + 1))
    assert all(s["text_chars"] <= 500 for s in sections)
    assert sections[1]["text_path"] == f"text/{doc_id}/0002.txt"


def test_hwp_is_skipped_with_a_korean_reason(policy_conn, add_doc, hwp_bytes):
    # The fixture is an OLE signature followed by zeros: a broken file, not a readable HWP 5.
    doc_id = add_doc("hwp", hwp_bytes)
    assert parse_pending(policy_conn) == {"parsed": 0, "skipped": 1, "errors": 0}
    doc = policy_repo.get_document(policy_conn, doc_id)
    assert doc["status"] == "skipped" and "HWP" in doc["status_detail"] and "읽지 못합니다" in doc["status_detail"]
    assert doc["text_path"] is None


def test_non_ole_hwp_is_skipped_not_an_error(policy_conn, add_doc):
    doc_id = add_doc("hwp", b"plain bytes that are not an OLE container")
    assert parse_pending(policy_conn) == {"parsed": 0, "skipped": 1, "errors": 0}
    doc = policy_repo.get_document(policy_conn, doc_id)
    assert doc["status"] == "skipped" and doc["status_detail"] == "HWP 5 형식이 아니어서 읽지 못합니다."


def test_short_text_is_skipped(policy_conn, add_doc):
    doc_id = add_doc("html", "<div id='main'>너무 짧은 글</div>".encode("utf-8"))
    assert parse_pending(policy_conn)["skipped"] == 1
    doc = policy_repo.get_document(policy_conn, doc_id)
    assert doc["status"] == "skipped" and "짧" in doc["status_detail"] or "적" in doc["status_detail"]
    assert policy_repo.list_sections(policy_conn, document_id=doc_id) == []


def test_pdf_with_only_page_markers_counts_as_empty(policy_conn, add_doc, pdf_factory):
    doc_id = add_doc("pdf", pdf_factory(["", "", ""]))
    parse_pending(policy_conn)
    assert policy_repo.get_document(policy_conn, doc_id)["status"] == "skipped"


def test_parent_with_little_text_is_skipped_but_children_are_parsed(policy_conn, add_doc, pdf_factory):
    parent = add_doc("html", "<div id='main'>첨부 파일을 보세요</div>".encode("utf-8"), title="공지")
    child = add_doc("pdf", pdf_factory(["z" * 300]), parent_id=parent, title="첨부")
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 1, "errors": 0}
    assert policy_repo.get_document(policy_conn, parent)["status"] == "skipped"
    assert "첨부" in policy_repo.get_document(policy_conn, parent)["status_detail"]
    assert policy_repo.get_document(policy_conn, child)["status"] == "parsed"


def test_parent_with_enough_text_is_parsed_too(policy_conn, add_doc, pdf_factory):
    parent = add_doc("html", f"<div id='main'><p>{LONG}</p></div>".encode("utf-8"))
    add_doc("pdf", pdf_factory(["z" * 300]), parent_id=parent)
    assert parse_pending(policy_conn)["parsed"] == 2


def test_broken_file_becomes_an_error_and_others_continue(policy_conn, add_doc, pdf_factory):
    bad = add_doc("pdf", b"%PDF-1.4 this is broken")
    good = add_doc("pdf", pdf_factory(["g" * 300]))
    result = parse_pending(policy_conn)
    assert result == {"parsed": 1, "skipped": 0, "errors": 1}
    assert policy_repo.get_document(policy_conn, bad)["status"] == "error"
    assert policy_repo.get_document(policy_conn, bad)["status_detail"]
    assert policy_repo.get_document(policy_conn, good)["status"] == "parsed"


def test_missing_raw_file_is_an_error(policy_conn, add_doc):
    doc_id = add_doc("html", b"<p>x</p>")
    doc = policy_repo.get_document(policy_conn, doc_id)
    config.data_path(doc["raw_path"]).unlink()
    assert parse_pending(policy_conn)["errors"] == 1
    assert policy_repo.get_document(policy_conn, doc_id)["status"] == "error"


def test_superseded_unparsed_document_is_not_parsed(policy_conn, add_doc):
    url = "https://x/same"
    old = add_doc("html", f"<div id='main'>{LONG} old</div>".encode("utf-8"), url=url)
    new = add_doc("html", f"<div id='main'>{LONG} new</div>".encode("utf-8"), url=url)
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 1, "errors": 0}
    assert policy_repo.get_document(policy_conn, old)["status"] == "skipped"
    assert policy_repo.get_document(policy_conn, new)["status"] == "parsed"


def test_only_fetched_documents_are_touched_and_rerun_is_empty(policy_conn, add_doc):
    add_doc("html", f"<div id='main'>{LONG}</div>".encode("utf-8"))
    assert parse_pending(policy_conn)["parsed"] == 1
    assert parse_pending(policy_conn) == {"parsed": 0, "skipped": 0, "errors": 0}


def test_txt_document_with_cp949_bytes(policy_conn, add_doc):
    text = "연말정산 안내문. " * 40
    doc_id = add_doc("txt", text.encode("cp949"))
    parse_pending(policy_conn)
    stored = config.data_path(policy_repo.get_document(policy_conn, doc_id)["text_path"]).read_text(encoding="utf-8")
    assert stored.startswith("연말정산 안내문.")


# --- an attachment that repeats its parent ----------------------------------------------------


def _read_text(doc: dict) -> str:
    return config.data_path(doc["text_path"]).read_text(encoding="utf-8")


def test_child_that_repeats_the_parent_is_skipped(policy_conn, add_doc, pdf_factory):
    parent = add_doc("html", f"<div id='main'><p>{LONG}</p></div>".encode("utf-8"))
    child = add_doc("txt", LONG.encode("utf-8"), parent_id=parent)
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 1, "errors": 0}
    assert policy_repo.get_document(policy_conn, parent)["status"] == "parsed"
    doc = policy_repo.get_document(policy_conn, child)
    assert doc["status"] == "skipped" and "게시글 본문과 같은" in doc["status_detail"]
    assert doc["text_path"] is None
    assert policy_repo.list_sections(policy_conn, document_id=child) == []


def test_parent_that_is_contained_in_a_bigger_child_is_demoted(policy_conn, add_doc):
    bigger = LONG + " ".join(f"추가 설명 {chr(0xAC00 + i)}{chr(0xAC00 + i * 7)}항목 내용" for i in range(200))
    parent = add_doc("html", f"<div id='main'><p>{LONG}</p></div>".encode("utf-8"))
    child = add_doc("txt", bigger.encode("utf-8"), parent_id=parent)
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 1, "errors": 0}
    parent_doc = policy_repo.get_document(policy_conn, parent)
    assert parent_doc["status"] == "skipped" and "첨부 파일에 같은 내용" in parent_doc["status_detail"]
    sections = policy_repo.list_sections(policy_conn, document_id=parent)
    assert sections and all(s["status"] == "skipped" for s in sections)
    assert policy_repo.get_document(policy_conn, child)["status"] == "parsed"
    assert policy_repo.list_sections(policy_conn, document_id=child)


def test_parent_parsed_in_an_earlier_call_is_never_demoted(policy_conn, add_doc):
    parent = add_doc("html", f"<div id='main'><p>{LONG}</p></div>".encode("utf-8"))
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 0, "errors": 0}
    bigger = LONG + " ".join(f"추가 설명 {chr(0xAC00 + i)}{chr(0xAC00 + i * 7)}항목 내용" for i in range(200))
    child = add_doc("txt", bigger.encode("utf-8"), parent_id=parent)
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 0, "errors": 0}
    assert policy_repo.get_document(policy_conn, parent)["status"] == "parsed"
    assert policy_repo.get_document(policy_conn, child)["status"] == "parsed"
    assert all(s["status"] == "pending" for s in policy_repo.list_sections(policy_conn, document_id=parent))


def test_parents_are_processed_before_children(policy_conn, add_doc):
    # The child is inserted first (lower id) but must still see the parent's text.
    child_first = add_doc("txt", LONG.encode("utf-8"))
    parent = add_doc("html", f"<div id='main'><p>{LONG}</p></div>".encode("utf-8"))
    policy_conn.execute("UPDATE documents SET parent_id=? WHERE id=?", (parent, child_first))
    policy_conn.commit()
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 1, "errors": 0}
    assert policy_repo.get_document(policy_conn, parent)["status"] == "parsed"
    assert policy_repo.get_document(policy_conn, child_first)["status"] == "skipped"


# --- income year of a year-end settlement document ---------------------------------------------


@pytest.mark.parametrize("title,text,expected", [
    ("2025년 연말정산 신고안내(책자)", "", 2025),
    ("월세액 · 주택자금 공제의 이해(2025년)", "", 2025),
    ("근로자를 위한 신고안내(리플릿)", "2025년 귀속 연말정산 ...", 2025),
    ("’25년 귀속 일괄제공 서비스 도움자료", "", 2025),
    ("2026년 개정세법 요약", "... 2025년 귀속 ...", 2026),  # the title wins over the text
    ("연말정산 종합 안내", "글자크기", None),
    ("연말정산 종합 안내", "가" * 3000 + "2025년 귀속", None),  # only the opening of the text counts
])
def test_cycle_tax_year(title, text, expected):
    assert cycle_tax_year(title, text) == expected


@pytest.mark.parametrize("today,expected", [
    (date(2026, 12, 3), 2026), (date(2027, 1, 15), 2026), (date(2027, 3, 31), 2026),
    (date(2027, 4, 1), 2027),
])
def test_target_tax_year(today, expected):
    assert target_tax_year(today) == expected


def test_yearend_documents_get_their_income_year(policy_conn, monkeypatch, pdf_factory):
    monkeypatch.setattr(config, "today_local", lambda: date(2026, 12, 3))
    cycle = policy_repo.upsert_source(
        policy_conn, key="t.cycle", name="주기", domain="tax", kind="page", url="https://c/",
        config={"adapter": "page", "cycle": "yearend"})
    plain = policy_repo.upsert_source(
        policy_conn, key="t.plain", name="일반", domain="tax", kind="page", url="https://p/",
        config={"adapter": "page"})
    counter = [0]

    def add(source_id, title, meta=None):
        counter[0] += 1
        digest = f"{counter[0]:064x}"
        rel = f"raw/c/{digest[:2]}/{digest}.pdf"
        path = config.data_path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pdf_factory([f"{counter[0]} " + "x" * 300]))
        return policy_repo.insert_document(
            policy_conn, source_id=source_id, url=f"https://c/{counter[0]}", title=title, format="pdf",
            content_hash=digest, raw_path=rel, meta=meta or {})

    booklet = add(cycle, "2025년 연말정산 신고안내(책자)")
    summary = add(cycle, "2026년 개정세법 요약")
    has_year = add(cycle, "2025년 연말정산 안내", meta={"tax_year": 2024, "note": "keep"})
    no_cycle = add(plain, "2025년 연말정산 안내(다른 출처)", meta={"note": "keep"})
    parse_pending(policy_conn)
    meta = lambda doc_id: policy_repo.get_document(policy_conn, doc_id)["meta"]  # noqa: E731
    assert meta(booklet) == {"tax_year": 2025, "basis": "previous_year", "as_of": "2025-12-31"}
    assert meta(summary) == {"tax_year": 2026, "basis": "current", "as_of": "2026-12-31"}
    assert meta(has_year) == {"tax_year": 2024, "note": "keep"}
    assert meta(no_cycle) == {"note": "keep"}


def test_source_can_ask_for_more_text_than_the_general_minimum(policy_conn, add_doc, source_id, pdf_factory):
    # A page that is only a list of links: longer than 200 characters, still nothing to read.
    policy_repo.upsert_source(
        policy_conn, key="t.src", name="테스트", domain="tax", kind="page", url="https://x/",
        config={"adapter": "page", "selectors": ["#main"], "min_chars": 1000},
    )
    page = add_doc("html", f"<div id='main'><p>{LONG}</p></div>".encode("utf-8"), title="목록")
    child = add_doc("pdf", pdf_factory(["z" * 300]), parent_id=page, title="첨부")
    assert parse_pending(policy_conn) == {"parsed": 1, "skipped": 1, "errors": 0}
    assert policy_repo.get_document(policy_conn, page)["status"] == "skipped"
    assert "첨부" in policy_repo.get_document(policy_conn, page)["status_detail"]
    # the higher minimum is for the page itself, not for its files
    assert policy_repo.get_document(policy_conn, child)["status"] == "parsed"
