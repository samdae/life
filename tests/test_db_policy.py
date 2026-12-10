from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from life.core.db import conn as db_conn
from life.apps.benefits.repo import policy as repo


def make_source(conn, key="nts.test", domain="tax"):
    return repo.upsert_source(conn, key=key, name="테스트", domain=domain, kind="page",
                              url="https://example.org/" + key, config={"adapter": "page", "k": "한글"})


def make_doc(conn, source_id, url="https://example.org/a", content_hash="h1", **kw):
    return repo.insert_document(conn, source_id=source_id, url=url, title="문서", format="html",
                                content_hash=content_hash, raw_path="raw/x/h1.html", **kw)


def make_item(conn, doc_id, *, title="월세액 세액공제", domain="tax", aliases=None, summary="요약",
              status="시행중", section_id=None, key=None, **kw):
    return repo.insert_item(
        conn, key=key or repo.unique_item_key(conn, domain, title), domain=domain, kind="benefit",
        title=title, aliases=aliases or [], summary=summary, status=status, confirmed=True,
        effective_from=None, effective_to=None, tax_year=2025, basis_note=None, as_of="2026-01-01",
        body=kw.get("body", {"conditions": [], "benefit": {"text": "공제"}}), document_id=doc_id,
        section_id=section_id)


def update(conn, item_id, doc_id, **over):
    args = dict(title="월세액 세액공제", aliases=["월세공제"], summary="요약2", kind="benefit",
                status="시행중", confirmed=False, effective_from="2026-01-01", effective_to=None,
                tax_year=2026, basis_note="note", as_of="2026-06-01", body={"v": 2},
                document_id=doc_id, section_id=None, change_summary="바뀜")
    args.update(over)
    return repo.update_item(conn, item_id, **args)


# --- sources ---------------------------------------------------------------------------------


def test_sources_roundtrip(policy_conn):
    sid = make_source(policy_conn)
    src = repo.get_source(policy_conn, sid)
    assert src["config"] == {"adapter": "page", "k": "한글"}
    assert "config_json" not in src
    assert src["enabled"] is True
    raw = policy_conn.execute("SELECT config_json FROM sources").fetchone()[0]
    assert "한글" in raw  # ensure_ascii=False

    sid2 = repo.upsert_source(policy_conn, key="nts.test", name="바뀐 이름", domain="tax",
                              kind="page", url="u", config={}, enabled=False)
    assert sid2 == sid
    assert repo.get_source(policy_conn, sid)["name"] == "바뀐 이름"
    assert repo.get_source(policy_conn, sid)["enabled"] is False
    assert repo.list_sources(policy_conn) == []
    assert len(repo.list_sources(policy_conn, enabled_only=False)) == 1
    assert repo.get_source(policy_conn, 999) is None


def test_mark_source_checked(policy_conn):
    sid = make_source(policy_conn)
    repo.mark_source_checked(policy_conn, sid, error="boom")
    src = repo.get_source(policy_conn, sid)
    assert src["last_error"] == "boom" and src["last_checked_at"].endswith("Z")
    repo.mark_source_checked(policy_conn, sid)
    assert repo.get_source(policy_conn, sid)["last_error"] is None


# --- documents -------------------------------------------------------------------------------


def test_documents_superseded(policy_conn):
    sid = make_source(policy_conn)
    assert repo.url_is_known(policy_conn, "https://example.org/a") is False
    d1 = make_doc(policy_conn, sid, meta={"tax_year": 2025})
    assert repo.url_is_known(policy_conn, "https://example.org/a") is True
    assert repo.get_document(policy_conn, d1)["meta"] == {"tax_year": 2025}
    assert repo.latest_document_for_url(policy_conn, "https://example.org/a")["id"] == d1
    d2 = make_doc(policy_conn, sid, content_hash="h2")
    d_other = make_doc(policy_conn, sid, url="https://example.org/b", content_hash="h1")
    assert repo.get_document(policy_conn, d1)["superseded_by"] == d2
    assert repo.get_document(policy_conn, d2)["superseded_by"] is None
    assert repo.get_document(policy_conn, d_other)["superseded_by"] is None
    assert repo.latest_document_for_url(policy_conn, "https://example.org/a")["id"] == d2
    assert repo.find_document(policy_conn, "https://example.org/a", "h1")["id"] == d1
    assert repo.find_document(policy_conn, "https://example.org/a", "zz") is None
    assert repo.latest_document_for_url(policy_conn, "https://nope") is None
    assert repo.get_document(policy_conn, 999) is None


def test_duplicate_document_is_rejected_and_rolled_back(policy_conn):
    sid = make_source(policy_conn)
    make_doc(policy_conn, sid)
    with pytest.raises(sqlite3.IntegrityError):
        make_doc(policy_conn, sid)
    assert not policy_conn.in_transaction


def test_list_documents_and_status(policy_conn):
    s1, s2 = make_source(policy_conn, "a"), make_source(policy_conn, "b")
    d1 = make_doc(policy_conn, s1, url="u1")
    d2 = make_doc(policy_conn, s2, url="u2")
    make_doc(policy_conn, s2, url="u3")
    assert [d["id"] for d in repo.list_documents(policy_conn, source_id=s2)] == [d2, d2 + 1]
    assert len(repo.list_documents(policy_conn, limit=2)) == 2
    repo.set_document_text(policy_conn, d1, text_path="text/1.txt", text_chars=500)
    doc = repo.get_document(policy_conn, d1)
    assert (doc["status"], doc["text_path"], doc["text_chars"]) == ("parsed", "text/1.txt", 500)
    assert [d["id"] for d in repo.list_documents(policy_conn, status="parsed")] == [d1]
    repo.set_document_status(policy_conn, d2, "skipped", "너무 짧음")
    doc = repo.get_document(policy_conn, d2)
    assert (doc["status"], doc["status_detail"]) == ("skipped", "너무 짧음")


# --- sections --------------------------------------------------------------------------------


def secs(n, start=1):
    return [{"seq": start + i, "heading": f"h{i}", "text_path": f"text/1/{i}.txt", "text_chars": 10}
            for i in range(n)]


def test_sections_replace_and_status(policy_conn):
    sid = make_source(policy_conn)
    d1, d2 = make_doc(policy_conn, sid, url="u1"), make_doc(policy_conn, sid, url="u2")
    ids = repo.replace_sections(policy_conn, d1, secs(3))
    other = repo.replace_sections(policy_conn, d2, secs(1))
    assert len(ids) == 3 and ids == sorted(ids)
    assert repo.get_section(policy_conn, ids[0])["status"] == "pending"
    new_ids = repo.replace_sections(policy_conn, d1, secs(2))
    assert len(new_ids) == 2 and not set(new_ids) & set(ids)
    assert [s["seq"] for s in repo.list_sections(policy_conn, document_id=d1)] == [1, 2]
    assert repo.get_section(policy_conn, ids[0]) is None
    assert repo.list_sections(policy_conn, document_id=d2)[0]["id"] == other[0]
    all_secs = repo.list_sections(policy_conn)
    assert [(s["document_id"], s["seq"]) for s in all_secs] == [(d1, 1), (d1, 2), (d2, 1)]
    assert len(repo.list_sections(policy_conn, limit=1)) == 1
    repo.set_section_status(policy_conn, new_ids[0], "error", "실패")
    sec = repo.get_section(policy_conn, new_ids[0])
    assert (sec["status"], sec["status_detail"]) == ("error", "실패")
    assert len(repo.list_sections(policy_conn, status="pending")) == 2


def test_refresh_document_extraction_status(policy_conn):
    sid = make_source(policy_conn)
    d = make_doc(policy_conn, sid)
    a, b = repo.replace_sections(policy_conn, d, secs(2))
    repo.refresh_document_extraction_status(policy_conn, d)
    assert repo.get_document(policy_conn, d)["status"] == "fetched"
    repo.set_section_status(policy_conn, a, "extracted")
    repo.refresh_document_extraction_status(policy_conn, d)
    assert repo.get_document(policy_conn, d)["status"] == "fetched"
    repo.set_section_status(policy_conn, b, "skipped")
    repo.refresh_document_extraction_status(policy_conn, d)
    assert repo.get_document(policy_conn, d)["status"] == "extracted"


# --- items -----------------------------------------------------------------------------------


@pytest.fixture
def doc_id(policy_conn):
    return make_doc(policy_conn, make_source(policy_conn))


def test_insert_item_creates_version_and_source(policy_conn, doc_id):
    sec = repo.replace_sections(policy_conn, doc_id, secs(1))[0]
    iid = make_item(policy_conn, doc_id, aliases=["월세공제"], section_id=sec)
    item = repo.get_item(policy_conn, iid)
    assert item["aliases"] == ["월세공제"] and item["body"]["benefit"]["text"] == "공제"
    assert "body_json" not in item and "aliases_json" not in item
    assert item["confirmed"] is True and item["current_version"] == 1
    assert item["first_seen_at"] == item["updated_at"] == item["last_verified_at"]
    assert repo.get_item_by_key(policy_conn, item["key"])["id"] == iid
    assert repo.get_item_by_key(policy_conn, "none") is None
    assert repo.get_item(policy_conn, 999) is None

    versions = repo.list_versions(policy_conn, iid)
    assert len(versions) == 1 and versions[0]["change_summary"] is None
    snap = versions[0]["snapshot"]
    assert snap["title"] == item["title"] and snap["body"] == item["body"]
    assert snap["aliases"] == ["월세공제"] and snap["current_version"] == 1

    srcs = repo.list_item_sources(policy_conn, iid)
    assert len(srcs) == 1
    s = srcs[0]
    assert s["document_id"] == doc_id and s["section_id"] == sec and s["stale"] is False
    assert s["doc_title"] == "문서" and s["doc_url"] == "https://example.org/a"
    assert s["doc_format"] == "html" and s["section_heading"] == "h0"
    assert s["section_text_path"] == "text/1/0.txt"
    assert {"doc_publisher", "doc_published_at"} <= set(s)


def test_update_item_versions(policy_conn, doc_id):
    iid = make_item(policy_conn, doc_id)
    d2 = make_doc(policy_conn, 1, url="https://example.org/z", content_hash="zz")
    v = update(policy_conn, iid, d2)
    assert v == 2
    item = repo.get_item(policy_conn, iid)
    assert item["current_version"] == 2 and item["confirmed"] is False
    assert item["body"] == {"v": 2} and item["aliases"] == ["월세공제"]
    assert item["tax_year"] == 2026 and item["basis_note"] == "note"
    versions = repo.list_versions(policy_conn, iid)
    assert [x["version"] for x in versions] == [2, 1]
    assert versions[0]["change_summary"] == "바뀜" and versions[0]["document_id"] == d2
    assert versions[0]["snapshot"]["body"] == {"v": 2}
    assert versions[1]["snapshot"]["body"]["benefit"]["text"] == "공제"
    assert {s["document_id"] for s in repo.list_item_sources(policy_conn, iid)} == {doc_id, d2}
    # same source again: ignored, still one row for it
    assert update(policy_conn, iid, d2) == 3
    assert len(repo.list_item_sources(policy_conn, iid)) == 2


def test_touch_item_verified(policy_conn, doc_id):
    iid = make_item(policy_conn, doc_id)
    policy_conn.execute("UPDATE items SET last_verified_at='2020-01-01T00:00:00Z' WHERE id=?", (iid,))
    d2 = make_doc(policy_conn, 1, url="u2", content_hash="x")
    repo.touch_item_verified(policy_conn, iid, document_id=d2, section_id=None, stale=True)
    item = repo.get_item(policy_conn, iid)
    assert item["last_verified_at"] == "2020-01-01T00:00:00Z"
    srcs = repo.list_item_sources(policy_conn, iid)
    assert [s["stale"] for s in srcs if s["document_id"] == d2] == [True]
    d3 = make_doc(policy_conn, 1, url="u3", content_hash="y")
    repo.touch_item_verified(policy_conn, iid, document_id=d3, section_id=None)
    assert repo.get_item(policy_conn, iid)["last_verified_at"] > "2020-01-01T00:00:00Z"
    repo.touch_item_verified(policy_conn, iid, document_id=d3, section_id=None)  # duplicate ignored
    assert len(repo.list_item_sources(policy_conn, iid)) == 3


def test_end_item(policy_conn, doc_id):
    iid = make_item(policy_conn, doc_id)
    repo.end_item(policy_conn, iid, ended_at="2026-12-31", reason="폐지")
    item = repo.get_item(policy_conn, iid)
    assert (item["status"], item["ended_at"], item["ended_reason"]) == ("종료", "2026-12-31", "폐지")


def test_evidence(policy_conn, doc_id):
    iid = make_item(policy_conn, doc_id)
    repo.add_evidence(policy_conn, iid, 1, [
        {"field": "benefit", "claim": "공제", "quote": "원문1", "document_id": doc_id,
         "section_id": None, "verified": True},
        {"field": "conditions[0]", "claim": "조건", "quote": "원문2", "document_id": doc_id,
         "section_id": None, "verified": False},
    ])
    ev = repo.list_evidence(policy_conn, iid)
    assert [(e["field"], e["verified"]) for e in ev] == [("benefit", True), ("conditions[0]", False)]
    update(policy_conn, iid, doc_id)
    assert repo.list_evidence(policy_conn, iid) == []  # current version is now 2
    assert len(repo.list_evidence(policy_conn, iid, version=1)) == 2
    repo.add_evidence(policy_conn, iid, 2, [
        {"field": "benefit", "claim": "c", "quote": "q", "document_id": doc_id,
         "section_id": None, "verified": True}])
    assert len(repo.list_evidence(policy_conn, iid)) == 1
    assert repo.list_evidence(policy_conn, 999) == []


def test_list_items_filters(policy_conn, doc_id):
    a = make_item(policy_conn, doc_id, title="가나다라", status="시행중")
    b = make_item(policy_conn, doc_id, title="마바사아", status="종료")
    c = make_item(policy_conn, doc_id, title="자차카타", status="예고", domain="benefit")
    assert [i["id"] for i in repo.list_items(policy_conn)] == [a, c]
    assert [i["id"] for i in repo.list_items(policy_conn, statuses=None)] == [a, b, c]
    assert [i["id"] for i in repo.list_items(policy_conn, domain="benefit")] == [c]
    assert [i["id"] for i in repo.list_items(policy_conn, statuses=("종료",))] == [b]
    assert repo.list_items(policy_conn, statuses=()) == []
    assert len(repo.list_items(policy_conn, statuses=None, limit=2)) == 2


# --- search and keys -------------------------------------------------------------------------


def test_unique_item_key(policy_conn, doc_id):
    assert repo.unique_item_key(policy_conn, "tax", "월세액  세액공제") == "tax.월세액-세액공제"
    assert repo.unique_item_key(policy_conn, "tax", "A (B)/C: 100%!") == "tax.a-bc-100"
    assert repo.unique_item_key(policy_conn, "tax", "가" * 100) == "tax." + "가" * 60
    k1 = repo.unique_item_key(policy_conn, "tax", "월세액 세액공제")
    make_item(policy_conn, doc_id, title="월세액 세액공제", key=k1)
    k2 = repo.unique_item_key(policy_conn, "tax", "월세액 세액공제")
    assert k2 == k1 + "-2"
    make_item(policy_conn, doc_id, title="월세액 세액공제", key=k2)
    assert repo.unique_item_key(policy_conn, "tax", "월세액 세액공제") == k1 + "-3"
    assert repo.unique_item_key(policy_conn, "benefit", "월세액 세액공제") == "benefit.월세액-세액공제"


def test_search_scoring(policy_conn, doc_id):
    exact = make_item(policy_conn, doc_id, title="월세액 세액공제", summary="")
    contain = make_item(policy_conn, doc_id, title="월세액 세액공제 특례 안내", summary="")
    bigram = make_item(policy_conn, doc_id, title="월세 세액공제 신청", summary="")
    far = make_item(policy_conn, doc_id, title="전혀 다른 제목입니다", summary="")

    res = repo.search_items(policy_conn, "월세액 세액공제")
    scores = {i["id"]: s for i, s in res}
    assert res[0][0]["id"] == exact and scores[exact] == 1.0
    assert scores[contain] == pytest.approx(0.8)
    assert far not in scores
    # NFKC, case and punctuation are ignored
    assert repo.search_items(policy_conn, "월세액-세액공제!")[0][0]["id"] == exact
    # bigram jaccard: query "월세세액공제" vs "월세세액공제신청"? use a pure bigram case
    res = repo.search_items(policy_conn, "월세액 공제 세금")
    got = {i["id"]: s for i, s in res}
    nq = {"월세", "세액", "액공", "공제", "제세", "세금"}
    # query norm is 월세액공제세금
    q = "월세액공제세금"
    qb = {q[i:i + 2] for i in range(len(q) - 1)}
    t = "월세세액공제신청"
    tb = {t[i:i + 2] for i in range(len(t) - 1)}
    assert got[bigram] == pytest.approx(len(qb & tb) / len(qb | tb))
    assert nq  # silence unused
    # below threshold
    assert repo.search_items(policy_conn, "zzzz") == []
    assert repo.search_items(policy_conn, "   ") == []


def test_search_term_bonus_alias_and_filters(policy_conn, doc_id):
    a = make_item(policy_conn, doc_id, title="월세액 세액공제", aliases=["월세 공제"],
                  summary="무주택 근로자의 월세 세액 부담을 줄여 줍니다")
    b = make_item(policy_conn, doc_id, title="월세 지원금", domain="benefit", status="종료", summary="")
    # alias exact match, capped at 1.0
    res = repo.search_items(policy_conn, "월세 공제")
    assert res[0][0]["id"] == a and res[0][1] == pytest.approx(1.0)
    res = dict((i["id"], s) for i, s in repo.search_items(policy_conn, "월세액 세액"))
    assert res[a] == pytest.approx(0.8 + 0.1 * 0.5)  # only '세액' occurs in the summary
    res = dict((i["id"], s) for i, s in repo.search_items(policy_conn, "월세액 공제"))
    assert res[a] == pytest.approx(0.8)  # no term occurs in the summary
    # filters
    assert {i["id"] for i, _ in repo.search_items(policy_conn, "월세")} == {a, b}
    assert {i["id"] for i, _ in repo.search_items(policy_conn, "월세", domain="benefit")} == {b}
    assert {i["id"] for i, _ in repo.search_items(policy_conn, "월세", statuses=("종료",))} == {b}
    assert len(repo.search_items(policy_conn, "월세", limit=1)) == 1
    # score is capped at 1.0
    assert all(s <= 1.0 for _, s in repo.search_items(policy_conn, "월세 공제 무주택"))


# --- connection ------------------------------------------------------------------------------


def test_connection_setup(life_home):
    c = db_conn.connect_policy()
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 2
        assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert isinstance(c.execute("SELECT 1 AS x").fetchone(), sqlite3.Row)
    finally:
        c.close()
    db_conn.init_all()  # idempotent
    c = db_conn.connect_family()
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 11
        assert c.member_id is None
    finally:
        c.close()
    c = db_conn.connect_me()  # the first member's file, with the family's attached
    try:
        assert c.member_id == db_conn.OWNER_ID
        assert c.execute("PRAGMA user_version").fetchone()[0] == 2  # member version 2: the assistant's tables
        assert c.execute("PRAGMA family.user_version").fetchone()[0] == 11
    finally:
        c.close()


def test_version_1_databases_are_migrated_and_keep_their_rows(life_home):
    import life.core.config as config

    # a me.db made by the first release, with one verdict in it
    me_path = config.me_db_path()
    for suffix in ("", "-wal", "-shm"):  # the fixture may have made a current one already
        Path(str(me_path) + suffix).unlink(missing_ok=True)
    old = sqlite3.connect(str(me_path))
    old.executescript((Path(db_conn.__file__).parent / "schema_me.sql").read_text(encoding="utf-8"))
    old.execute("PRAGMA user_version=1")
    old.execute("INSERT INTO matches (item_id, item_version, profile_hash, verdict, stage, why, created_at)"
                " VALUES (1, 1, 'h', '해당', 'llm', '이유', '2026-12-01T00:00:00Z')")
    old.commit()
    old.close()
    for suffix in ("", "-wal", "-shm"):  # nor the owner's member file
        Path(str(config.member_db_path(db_conn.OWNER_ID)) + suffix).unlink(missing_ok=True)
    c = db_conn.connect_me()
    try:
        assert c.execute("PRAGMA family.user_version").fetchone()[0] == 11
        assert [tuple(r) for r in c.execute("SELECT verdict, why, tags_json FROM matches")] == [("해당", "이유", None)]
        c.execute("INSERT INTO matches (item_id, item_version, profile_hash, verdict, stage, why, created_at)"
                  " VALUES (2, 1, 'h', '비해당', 'triage', '간단 검토', '2026-12-01T00:00:00Z')")
        assert c.execute("SELECT COUNT(*) FROM triage").fetchone()[0] == 0
        for table in ("chat_turns", "apps", "app_records"):
            assert c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        c.execute("INSERT INTO item_states (item_id, state, until_day, updated_at)"
                  " VALUES (1, 'using', '2027-03-31', '2026-12-08T00:00:00Z')")
        c.execute("INSERT INTO profile (key, value_json, source, updated_at) VALUES ('x', '1', 'chat', 'now')")
    finally:
        c.close()
    p = db_conn.connect_policy()
    try:
        assert p.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0] == 0
        assert p.execute("SELECT COUNT(*) FROM seen_lines").fetchone()[0] == 0
    finally:
        p.close()
