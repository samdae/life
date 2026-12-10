import copy

import pytest

from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget, BudgetExhausted, LLMError, LLMOutputError, LLMQuotaError
from life.apps.benefits.pipeline.upsert import upsert_extracted


def run(conn, provider, items, doc, sec, text, budget=None):
    return upsert_extracted(conn, provider, [copy.deepcopy(i) for i in items], document=doc,
                            section=sec, section_text=text, domain="tax",
                            budget=budget or Budget(10))


def resolve_resp(relation, key=None, summary=None, idx=0):
    return {"resolve": {"decisions": [{"new_index": idx, "relation": relation, "match_key": key,
                                       "change_summary": summary}]}}


def test_new_item_with_evidence_and_flags(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc()
    bad = extracted()
    bad["conditions"].append({"field": None, "op": "text", "value_json": None, "text": "x",
                              "hard": True, "quote": "원문에 없는 구절이다"})
    stats = run(policy_conn, FakeProvider(), [bad], doc, sec, text)
    assert stats == {"new": 1, "updated": 0, "verified": 0, "stale": 0}
    item = policy_repo.list_items(policy_conn)[0]
    assert item["key"] == "tax.월세-세액공제"
    assert item["as_of"] == "2026-11-01"
    body = item["body"]
    assert body["conditions"][0]["quote_verified"] is True and body["conditions"][0]["hard"] is True
    assert body["conditions"][1]["quote_verified"] is False and body["conditions"][1]["hard"] is False
    assert body["benefit"]["quote_verified"] and body["actions"][0]["quote_verified"]
    assert body["base"] == {"document_id": doc["id"], "section_id": sec["id"],
                            "source_id": doc["source_id"], "doc_url": doc["url"], "as_of": "2026-11-01"}
    assert body["amendments"] == [] and item["basis_note"] is None
    ev = policy_repo.list_evidence(policy_conn, item["id"])
    fields = {e["field"]: e for e in ev}
    assert set(fields) == {"conditions[0]", "conditions[1]", "benefit", "actions[0]"}
    assert fields["conditions[1]"]["verified"] is False
    assert all(e["document_id"] == doc["id"] and e["section_id"] == sec["id"] for e in ev)


def test_basis_note_previous_year(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc(meta={"basis": "previous_year", "tax_year": 2025, "as_of": "2025-12-31"})
    run(policy_conn, FakeProvider(), [extracted(tax_year=2025)], doc, sec, text)
    item = policy_repo.list_items(policy_conn)[0]
    assert item["basis_note"] == "2025년 귀속 자료 기준입니다. 올해 개정 여부는 확인이 필요합니다."
    assert item["as_of"] == "2025-12-31"


def test_same_identical_no_llm(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc()
    run(policy_conn, FakeProvider(), [extracted()], doc, sec, text)
    doc2, sec2, text2 = mk_doc(url="https://x/b", source_key="s2", published_at="2026-12-01")
    fp = FakeProvider()
    stats = run(policy_conn, fp, [extracted(summary="다른 요약")], doc2, sec2, text2)
    assert stats["verified"] == 1 and stats["new"] == 0 and fp.calls == []
    item = policy_repo.list_items(policy_conn)[0]
    assert item["current_version"] == 1 and item["summary"] != "다른 요약"
    srcs = policy_repo.list_item_sources(policy_conn, item["id"])
    assert len(srcs) == 2 and not srcs[1]["stale"]


def test_same_older_document_is_stale(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc(published_at="2026-11-01")
    run(policy_conn, FakeProvider(), [extracted()], doc, sec, text)
    doc2, sec2, text2 = mk_doc(url="https://x/b", source_key="s2", published_at="2026-01-01")
    stats = run(policy_conn, FakeProvider(), [extracted()], doc2, sec2, text2)
    assert stats["stale"] == 1 and stats["verified"] == 0
    item = policy_repo.list_items(policy_conn)[0]
    assert policy_repo.list_item_sources(policy_conn, item["id"])[1]["stale"]


def test_wording_difference_decided_same(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc()
    run(policy_conn, FakeProvider(), [extracted()], doc, sec, text)
    key = policy_repo.list_items(policy_conn)[0]["key"]
    doc2, sec2, text2 = mk_doc(url="https://x/b", source_key="s2")
    fp = FakeProvider(resolve_resp("same", key))
    new = extracted(benefit={"text": "월세의 15% 공제", "rate_text": "15%", "limit_text": None, "quote": None})
    stats = run(policy_conn, fp, [new], doc2, sec2, text2)
    assert stats["verified"] == 1 and len(fp.calls) == 1 and fp.calls[0]["tier"] == "normal"
    item = policy_repo.list_items(policy_conn)[0]
    assert item["current_version"] == 1
    assert item["body"]["benefit"]["text"] == "월세액의 15% 세액공제"
    assert '"key"' in fp.calls[0]["prompt"]


def _base(policy_conn, mk_doc, extracted, **doc_kw):
    doc, sec, text = mk_doc(**doc_kw)
    run(policy_conn, FakeProvider(), [extracted()], doc, sec, text)
    return doc, policy_repo.list_items(policy_conn)[0]


def test_update_restatement_same_url_newer(policy_conn, mk_doc, extracted):
    doc, item = _base(policy_conn, mk_doc, extracted)
    doc2, sec2, text2 = mk_doc(url=doc["url"], published_at="2026-12-01")
    new = extracted(benefit={"text": "월세액의 17% 세액공제", "rate_text": "17%", "limit_text": None,
                             "quote": "월세액의 15%를 세액공제"})
    fp = FakeProvider(resolve_resp("update", item["key"], "공제율이 올랐다."))
    stats = run(policy_conn, fp, [new], doc2, sec2, text2)
    assert stats["updated"] == 1
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert cur["current_version"] == 2 and cur["as_of"] == "2026-12-01"
    assert cur["body"]["benefit"]["rate_text"] == "17%"
    assert cur["body"]["base"]["document_id"] == doc2["id"]
    assert policy_repo.list_versions(policy_conn, item["id"])[0]["change_summary"] == "공제율이 올랐다."
    ev = policy_repo.list_evidence(policy_conn, item["id"])
    assert ev and all(e["document_id"] == doc2["id"] for e in ev)


def test_update_restatement_same_source_page_and_file_only(policy_conn, mk_doc, extracted):
    for kind, expect_updated in (("page", 1), ("board", 0)):
        _, item = _base(policy_conn, mk_doc, extracted, url=f"https://x/{kind}1",
                        source_key=f"src-{kind}", kind=kind)
        doc2, sec2, text2 = mk_doc(url=f"https://x/{kind}2", source_key=f"src-{kind}", kind=kind,
                                   published_at="2026-12-01")
        new = extracted(status="예고", confirmed=False)
        fp = FakeProvider(resolve_resp("update", item["key"], "예고"))
        run(policy_conn, fp, [new], doc2, sec2, text2)
        cur = policy_repo.get_item(policy_conn, item["id"])
        assert (cur["status"] == "예고") == bool(expect_updated), kind
        assert (len(cur["body"]["amendments"]) == 1) == (not expect_updated), kind
        policy_conn.execute("DELETE FROM items")  # keep the next round independent
        policy_conn.commit()


def test_update_restatement_older_is_stale(policy_conn, mk_doc, extracted):
    doc, item = _base(policy_conn, mk_doc, extracted, published_at="2026-11-01")
    doc2, sec2, text2 = mk_doc(url=doc["url"], published_at="2026-05-01")
    fp = FakeProvider(resolve_resp("update", item["key"], "x"))
    stats = run(policy_conn, fp, [extracted(status="예고")], doc2, sec2, text2)
    assert stats["stale"] == 1 and stats["updated"] == 0
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert cur["current_version"] == 1 and cur["status"] == "시행중"
    assert policy_repo.list_item_sources(policy_conn, item["id"])[-1]["stale"]


def test_restatement_keeps_only_later_amendments(policy_conn, mk_doc, extracted):
    doc, item = _base(policy_conn, mk_doc, extracted, published_at="2026-11-01")
    for url, as_of in (("https://o/1", "2026-11-15"), ("https://o/2", "2027-03-01")):
        d, s, t = mk_doc(url=url, source_key="press", kind="board", published_at=as_of)
        run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "보충")),
            [extracted(status="예고")], d, s, t)
    assert len(policy_repo.get_item(policy_conn, item["id"])["body"]["amendments"]) == 2
    d, s, t = mk_doc(url=doc["url"], published_at="2026-12-01")
    run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "새 판")),
        [extracted(status="시행예정")], d, s, t)
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert [a["as_of"] for a in cur["body"]["amendments"]] == ["2027-03-01"]


def test_amendment_replace_sort_and_cap(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    for n, as_of in enumerate(["2026-12-05", "2026-11-20", "2026-12-01"]):
        d, s, t = mk_doc(url=f"https://o/{n}", source_key="press", kind="board", published_at=as_of)
        run(policy_conn, FakeProvider(resolve_resp("update", item["key"], f"c{n}")),
            [extracted(status="예고", confirmed=False)], d, s, t)
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert [a["as_of"] for a in cur["body"]["amendments"]] == ["2026-11-20", "2026-12-01", "2026-12-05"]
    assert cur["status"] == "시행중" and cur["confirmed"] and cur["title"] == "월세 세액공제"
    assert cur["current_version"] == 4 and cur["as_of"] == "2026-11-01"
    am = cur["body"]["amendments"][0]
    assert am["status"] == "예고" and am["confirmed"] is False and am["change_summary"] == "c1"
    # same doc_url replaces
    d, s, t = mk_doc(url="https://o/0", source_key="press", kind="board", published_at="2026-12-09")
    run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "again")),
        [extracted(status="예고", confirmed=False)], d, s, t)
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert len(cur["body"]["amendments"]) == 3
    assert cur["body"]["amendments"][-1]["as_of"] == "2026-12-09"
    ev = policy_repo.list_evidence(policy_conn, item["id"])
    assert any(e["field"].startswith("amendments[2].") for e in ev)
    assert any(e["field"] == "conditions[0]" and e["document_id"] != d["id"] for e in ev)
    am_ev = [e for e in ev if e["field"] == "amendments[2].benefit"][0]
    assert am_ev["document_id"] == d["id"] and am_ev["section_id"] == s["id"]


def test_amendment_cap_ten(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    for n in range(12):
        d, s, t = mk_doc(url=f"https://o/{n}", source_key="press", kind="board",
                         published_at=f"2026-12-{n + 1:02d}")
        run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "c")), [extracted(status="예고")], d, s, t)
    am = policy_repo.get_item(policy_conn, item["id"])["body"]["amendments"]
    assert len(am) == 10 and am[0]["as_of"] == "2026-12-03" and am[-1]["as_of"] == "2026-12-12"


def test_two_sections_of_one_document_keep_their_own_amendment(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    d, s1, t = mk_doc(url="https://o/long", source_key="press", kind="board", published_at="2026-12-01")
    policy_conn.execute(
        "INSERT INTO sections (document_id, seq, heading, text_path, text_chars) VALUES (?, 2, 'h2', ?, ?)",
        (d["id"], s1["text_path"], len(t)))
    policy_conn.commit()
    s2 = policy_repo.list_sections(policy_conn, document_id=d["id"])[1]

    def amend(doc, sec, summary):
        run(policy_conn, FakeProvider(resolve_resp("update", item["key"], summary)),
            [extracted(status="예고", confirmed=False)], doc, sec, t)
        return policy_repo.get_item(policy_conn, item["id"])["body"]["amendments"]

    amend(d, s1, "앞 절")
    assert [a["change_summary"] for a in amend(d, s2, "뒤 절")] == ["앞 절", "뒤 절"]
    # the same section read again replaces only its own amendment
    assert [a["change_summary"] for a in amend(d, s2, "뒤 절 다시")] == ["앞 절", "뒤 절 다시"]
    # a newer version of the URL replaces everything the older version said
    d2, s3, _ = mk_doc(url="https://o/long", source_key="press", kind="board", published_at="2026-12-05")
    after = amend(d2, s3, "새 판")
    assert [a["change_summary"] for a in after] == ["새 판"] and after[0]["document_id"] == d2["id"]


def test_proposal_document_is_never_final(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc(meta={"proposal": True})
    run(policy_conn, FakeProvider(), [extracted(status="시행예정", confirmed=True),
                                      extracted(title="이미 끝난 특례", status="종료")], doc, sec, text)
    first, second = policy_repo.list_items(policy_conn, statuses=None)
    assert first["status"] == "예고" and first["confirmed"] is False
    assert second["status"] == "종료" and second["confirmed"] is False


@pytest.mark.parametrize("relation", ["update", "same"])
def test_ended_item_starts_over_from_any_source(policy_conn, mk_doc, extracted, relation):
    _, item = _base(policy_conn, mk_doc, extracted, source_key="calendar", kind="page")
    policy_repo.end_item(policy_conn, item["id"], ended_at="2026-11-10", reason="기한이 지났습니다.")
    d, s, t = mk_doc(url="https://o/next", source_key="calendar-next", kind="board",
                     published_at="2026-12-01")
    fp = FakeProvider(resolve_resp(relation, item["key"], "내년 일정"))
    stats = run(policy_conn, fp, [extracted()], d, s, t)
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert stats["updated"] == 1 and len(fp.calls) == 1
    assert cur["status"] == "시행중" and cur["ended_at"] is None and cur["ended_reason"] is None
    assert cur["body"]["base"]["document_id"] == d["id"] and cur["body"]["amendments"] == []
    assert cur["current_version"] == 2


def test_ended_item_is_not_revived_by_an_older_document(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted, published_at="2026-11-01")
    policy_repo.end_item(policy_conn, item["id"], ended_at="2026-11-10", reason="기한이 지났습니다.")
    d, s, t = mk_doc(url="https://o/old", source_key="press", kind="board", published_at="2026-05-01")
    stats = run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "x")), [extracted()], d, s, t)
    assert stats["stale"] == 1
    assert policy_repo.get_item(policy_conn, item["id"])["status"] == "종료"


def test_fallback_change_summary(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    d, s, t = mk_doc(url="https://o/1", source_key="press", kind="board")
    run(policy_conn, FakeProvider(resolve_resp("update", item["key"], None)),
        [extracted(status="예고", effective_from="2027-01-01")], d, s, t)
    cs = policy_repo.list_versions(policy_conn, item["id"])[0]["change_summary"]
    assert "상태 시행중 → 예고" in cs and "시행일" in cs


def test_different_and_bad_decisions_make_new_items(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    cases = [resolve_resp("different"),
             resolve_resp("same", "tax.없는-키"),
             {"resolve": {"decisions": []}},
             {"resolve": LLMOutputError("bad")}]
    for n, responses in enumerate(cases):
        d, s, t = mk_doc(url=f"https://o/{n}", source_key="press", kind="board")
        before = len(policy_repo.list_items(policy_conn, statuses=None))
        stats = run(policy_conn, FakeProvider(responses), [extracted(summary="변경", status="예고", effective_from=f"2027-01-0{n + 1}")], d, s, t)
        assert stats["new"] == 1
        assert len(policy_repo.list_items(policy_conn, statuses=None)) == before + 1
    keys = [i["key"] for i in policy_repo.list_items(policy_conn, statuses=None)]
    assert len(set(keys)) == len(keys) and "tax.월세-세액공제-2" in keys


@pytest.mark.parametrize("exc", [LLMQuotaError("limit"), LLMError("down")])
def test_resolve_errors_propagate_nothing_applied(policy_conn, mk_doc, extracted, exc):
    _, item = _base(policy_conn, mk_doc, extracted)
    d, s, t = mk_doc(url="https://o/1", source_key="press", kind="board")
    items = [extracted(title="전혀 다른 제도", summary="z"), extracted(status="예고")]
    with pytest.raises(type(exc)):
        run(policy_conn, FakeProvider({"resolve": exc}), items, d, s, t)
    assert len(policy_repo.list_items(policy_conn, statuses=None)) == 1
    assert policy_repo.get_item(policy_conn, item["id"])["current_version"] == 1


def test_budget_exhausted_propagates(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    d, s, t = mk_doc(url="https://o/1", source_key="press", kind="board")
    with pytest.raises(BudgetExhausted):
        run(policy_conn, FakeProvider(), [extracted(status="예고"), extracted(title="새 항목 하나", summary="z")],
            d, s, t, budget=Budget(0))
    assert len(policy_repo.list_items(policy_conn, statuses=None)) == 1


def test_one_resolve_call_for_many_and_alias_search(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted)
    d, s, t = mk_doc(url="https://o/1", source_key="press", kind="board")
    fp = FakeProvider({"resolve": {"decisions": [
        {"new_index": 0, "relation": "update", "match_key": item["key"], "change_summary": "a"},
        {"new_index": 1, "relation": "different", "match_key": None, "change_summary": None}]}})
    items = [extracted(title="무관한 이름", aliases=["월세 세액공제"], status="예고"),
             extracted(title="월세 세액공제 확대", status="예고")]
    b = Budget(5)
    stats = run(policy_conn, fp, items, d, s, t, budget=b)
    assert len(fp.calls) == 1 and b.used == 1
    assert stats["updated"] == 1 and stats["new"] == 1


def test_basis_note_follows_base_for_amendment(policy_conn, mk_doc, extracted):
    doc, sec, text = mk_doc(meta={"basis": "previous_year", "tax_year": 2025})
    run(policy_conn, FakeProvider(), [extracted(tax_year=2025)], doc, sec, text)
    item = policy_repo.list_items(policy_conn)[0]
    d, s, t = mk_doc(url="https://o/1", source_key="press", kind="board")
    run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "x")), [extracted(status="예고")], d, s, t)
    assert policy_repo.get_item(policy_conn, item["id"])["basis_note"].startswith("2025년 귀속")
    # a current restatement drops the note
    d, s, t = mk_doc(url=doc["url"], published_at="2026-12-01", meta={})
    run(policy_conn, FakeProvider(resolve_resp("update", item["key"], "y")), [extracted(status="시행예정")], d, s, t)
    assert policy_repo.get_item(policy_conn, item["id"])["basis_note"] is None


def test_other_title_family_from_same_page_source_is_an_amendment(policy_conn, mk_doc, extracted):
    _, item = _base(policy_conn, mk_doc, extracted, url="https://x/booklet", title="2025년 연말정산 신고안내(책자)")
    doc2, sec2, text2 = mk_doc(url="https://x/summary", title="개정세법 요약", published_at="2026-12-01")
    fp = FakeProvider(resolve_resp("update", item["key"], "요약본"))
    stats = run(policy_conn, fp, [extracted(status="예고")], doc2, sec2, text2)
    assert stats["updated"] == 1
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert len(cur["body"]["amendments"]) == 1
    assert cur["status"] == item["status"] == "시행중"
    assert cur["body"]["base"] == item["body"]["base"] and cur["current_version"] == 2


def test_new_edition_of_same_title_family_replaces_the_base(policy_conn, mk_doc, extracted):
    _, item = _base(
        policy_conn, mk_doc, extracted, url="https://x/ed2025", title="2025년 연말정산 신고안내(책자)",
        meta={"basis": "previous_year", "tax_year": 2025, "as_of": "2025-12-31"})
    assert item["basis_note"] is not None
    doc2, sec2, text2 = mk_doc(
        url="https://x/ed2026", title="2026년 연말정산 신고안내(책자)", published_at=None,
        meta={"basis": "current", "tax_year": 2026, "as_of": "2026-12-31"})
    fp = FakeProvider(resolve_resp("update", item["key"], "새 판"))
    stats = run(policy_conn, fp, [extracted(status="시행예정")], doc2, sec2, text2)
    assert stats["updated"] == 1
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert cur["body"]["base"]["document_id"] == doc2["id"] and cur["body"]["amendments"] == []
    assert cur["status"] == "시행예정" and cur["basis_note"] is None


def second_section(policy_conn, doc, sec, text):
    policy_conn.execute(
        "INSERT INTO sections (document_id, seq, heading, text_path, text_chars) VALUES (?, 2, 'h2', ?, ?)",
        (doc["id"], sec["text_path"], len(text)))
    policy_conn.commit()
    return policy_repo.list_sections(policy_conn, document_id=doc["id"])[1]


def test_fuller_part_of_the_same_document_takes_the_base(policy_conn, mk_doc, extracted):
    # the list of changes comes first in a booklet and says little about the rule itself
    doc, s1, text = mk_doc()
    thin = extracted(kind="change", summary="소득 기준이 올랐다.", conditions=[], actions=[],
                     benefit={"text": "", "rate_text": None, "limit_text": None, "quote": None},
                     changes=[{"text": "총급여 기준 7천만원에서 8천만원으로", "effective_from": None,
                               "quote": "총급여 8,000만원 이하 무주택 세대주는"}])
    run(policy_conn, FakeProvider(), [thin], doc, s1, text)
    item = policy_repo.list_items(policy_conn)[0]
    s2 = second_section(policy_conn, doc, s1, text)
    fp = FakeProvider(resolve_resp("update", item["key"], "요건과 준비물이 자세히 나온다."))
    stats = run(policy_conn, fp, [extracted()], doc, s2, text)
    assert stats["updated"] == 1
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert cur["kind"] == "rule" and cur["summary"] == "무주택 세대주의 월세액 일부를 공제한다."
    assert cur["body"]["base"]["section_id"] == s2["id"] and len(cur["body"]["conditions"]) == 1
    (former,) = cur["body"]["amendments"]
    assert former["section_id"] == s1["id"] and former["document_id"] == doc["id"]
    assert former["summary"] == "소득 기준이 올랐다." and former["changes"][0]["quote_verified"] is True
    assert former["change_summary"] == "같은 문서의 다른 부분에 나온 내용입니다."
    assert cur["current_version"] == 2
    assert policy_repo.list_versions(policy_conn, item["id"])[0]["change_summary"] == "요건과 준비물이 자세히 나온다."
    fields = {e["field"]: e["section_id"] for e in policy_repo.list_evidence(policy_conn, item["id"])}
    assert fields["conditions[0]"] == s2["id"] and fields["amendments[0].changes[0]"] == s1["id"]


def test_thinner_part_of_the_same_document_is_kept_beside_the_base(policy_conn, mk_doc, extracted):
    doc, s1, text = mk_doc()
    run(policy_conn, FakeProvider(), [extracted()], doc, s1, text)
    item = policy_repo.list_items(policy_conn)[0]
    s2 = second_section(policy_conn, doc, s1, text)
    question = extracted(summary="자주 묻는 질문", conditions=[], actions=[
        {"text": "현금영수증 제출", "due": None, "due_text": None, "documents": [], "quote": None}])

    def read(sec, summary):
        run(policy_conn, FakeProvider(resolve_resp("update", item["key"], summary)), [question], doc, sec, text)
        return policy_repo.get_item(policy_conn, item["id"])

    cur = read(s2, "준비물이 하나 더 나온다.")
    assert cur["body"]["base"] == item["body"]["base"] and cur["summary"] == item["summary"]
    assert len(cur["body"]["conditions"]) == 1
    assert [(a["section_id"], a["change_summary"]) for a in cur["body"]["amendments"]] ==         [(s2["id"], "준비물이 하나 더 나온다.")]
    # the same part read again replaces its own amendment
    assert [a["change_summary"] for a in read(s2, "다시 읽음")["body"]["amendments"]] == ["다시 읽음"]
    # and the base's own part read again replaces the base
    cur = read(s1, "본문이 바뀜")
    assert cur["summary"] == "자주 묻는 질문" and cur["body"]["conditions"] == []
    assert cur["body"]["base"]["section_id"] == s1["id"]
