"""What the extraction reads: reference editions, lines already read, news about others."""

from __future__ import annotations

from datetime import date

from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget
from life.apps.benefits.pipeline import gate
from life.apps.benefits.pipeline.extract import extract_pending

LONG = "".join(f"제{i}조 근로자의 월세액 세액공제 요건을 설명하는 긴 문장입니다 {i}\n" for i in range(20))


def resp(*items):
    return {"extract": {"items": list(items), "notes": ""}}


def test_a_reference_edition_is_skipped_when_a_plainer_document_sits_beside_it(policy_conn, mk_doc):
    mk_doc(url="https://x/guide", source_key="guide", title="연말정산 안내 페이지")  # the page itself
    _, booklet, _ = mk_doc(url="https://x/book", source_key="guide", title="2025년 연말정산 신고안내(책자)",
                           fmt="pdf")
    _, leaflet, _ = mk_doc(url="https://x/leaf", source_key="guide", title="근로자를 위한 신고안내(리플릿)",
                           fmt="pdf")
    _, qa, _ = mk_doc(url="https://x/qa", source_key="reform", title="세제개편안 문답자료", fmt="pdf")  # alone
    fp = FakeProvider(resp())
    stats = extract_pending(policy_conn, fp, budget=Budget(5))
    assert stats["skipped_reference"] == 1 and stats["sections"] == 3
    book = policy_repo.get_section(policy_conn, booklet["id"])
    assert book["status"] == "skipped" and book["status_detail"] == gate.REFERENCE_SKIP_NOTE
    assert policy_repo.get_section(policy_conn, leaflet["id"])["status"] == "extracted"
    assert policy_repo.get_section(policy_conn, qa["id"])["status"] == "extracted"


def test_lines_already_read_are_not_read_again(policy_conn, mk_doc, extracted):
    mk_doc(url="https://x/2025", text=LONG)
    _, same, _ = mk_doc(url="https://x/copy", text=LONG)
    changed = LONG.replace("제7조 근로자의 월세액", "제7조 올해부터 바뀐 근로자의 월세액")
    _, edition, _ = mk_doc(url="https://x/2026", text=changed)
    fp = FakeProvider(resp())
    stats = extract_pending(policy_conn, fp, budget=Budget(5))
    assert stats["sections"] == 2 and stats["skipped_seen"] == 1 and stats["partial"] == 1
    assert policy_repo.get_section(policy_conn, same["id"])["status_detail"] == gate.SEEN_SKIP_NOTE
    partial_prompt = fp.calls[1]["prompt"]
    assert "올해부터 바뀐" in partial_prompt and "제7조" in partial_prompt
    assert "제1조" not in partial_prompt and "제15조" not in partial_prompt   # far from the change
    assert "제5조" in partial_prompt and "제9조" in partial_prompt            # the context around it
    assert "이미 읽은 부분은" in partial_prompt
    assert policy_repo.get_section(policy_conn, edition["id"])["status"] == "extracted"


def test_a_partial_read_adds_to_an_item_instead_of_replacing_its_base(policy_conn, mk_doc, extracted):
    text = LONG + "총급여 8,000만원 이하 무주택 세대주는 월세액의 15%를 세액공제 받을 수 있습니다.\n"
    mk_doc(url="https://x/guide", text=text)
    extract_pending(policy_conn, FakeProvider(resp(extracted())), budget=Budget(5))
    new_text = text.replace("제3조 근로자의", "제3조 2026년부터 근로자의")
    mk_doc(url="https://x/guide", text=new_text)  # a new version of the same page
    small = extracted(summary="2026년부터 바뀐 내용", conditions=[], actions=[],
                      benefit={"text": "바뀐 혜택", "rate_text": None, "limit_text": None, "quote": None})
    fp = FakeProvider({"extract": {"items": [small], "notes": ""},
                       "resolve": {"decisions": [{"new_index": 0, "relation": "update",
                                                  "match_key": policy_repo.list_items(policy_conn)[0]["key"],
                                                  "change_summary": "보완"}]}})
    stats = extract_pending(policy_conn, fp, budget=Budget(5))
    assert stats["partial"] == 1
    [item] = policy_repo.list_items(policy_conn)
    assert item["summary"] == "무주택 세대주의 월세액 일부를 공제한다."  # the base stays
    assert item["body"]["amendments"][-1]["summary"] == "2026년부터 바뀐 내용"


def test_news_about_others_waits_when_there_is_a_profile(policy_conn, mk_doc):
    _, other, _ = mk_doc(url="https://x/p1", source_key="press", kind="board", title="글로벌최저한세 신고 안내",
                         text="다국적기업 그룹의 글로벌최저한세 정보신고서 제출 기한을 안내합니다.\n")
    _, mine, _ = mk_doc(url="https://x/p2", source_key="press", kind="board", title="근로·자녀장려금 신청",
                        text="근로자 가구와 자녀가 있는 가구는 장려금을 신청하세요.\n")
    profile = {"birth_year": 1990, "employment_types": ["정규직 근로자"], "children_birth_years": [2022]}
    fp = FakeProvider(resp())
    stats = extract_pending(policy_conn, fp, budget=Budget(5), profile=profile)
    assert stats["deferred"] == 1 and stats["sections"] == 1
    assert policy_repo.get_section(policy_conn, other["id"])["status"] == "pending"   # waits, not dropped
    assert policy_repo.get_section(policy_conn, mine["id"])["status"] == "extracted"
    stats = extract_pending(policy_conn, FakeProvider(resp()), budget=Budget(5))       # no profile: read
    assert stats["sections"] == 1


def test_owner_terms_follow_the_profile():
    employee = gate.owner_terms({"employment_types": ["정규직 근로자"], "houses_owned": 0, "birth_year": 1990,
                                 "children_birth_years": [], "marital_status": "미혼",
                                 "dependent_parents_count": 0, "disabled_self": False, "disabled_family": False,
                                 "expecting_child": False, "income_band": "200% 초과",
                                 "region_sido": "경기도", "region_sigungu": "고양시 일산동구"}, date(2026, 12, 7))
    assert {"연말정산", "월세", "청년", "경기", "고양"} <= employee
    assert not {"부가가치세", "종합부동산세", "자녀", "배우자", "노인", "장애인", "저소득"} & employee
    everyone = gate.owner_terms({}, date(2026, 12, 7))
    assert {"부가가치세", "종합부동산세", "자녀", "연말정산"} <= everyone


def test_compact_drops_page_numbers_leaders_and_running_headers():
    text = ("2025년 연말정산 신고안내\n1. 월세 세액공제 ··········· 12\n- 3 -\n본문 첫 줄입니다 여기\n\n\n\n"
            "2025년 연말정산 신고안내\n본문 둘째 줄입니다 여기\n14\n")
    assert gate.compact(text) == ("2025년 연말정산 신고안내\n본문 첫 줄입니다 여기\n\n본문 둘째 줄입니다 여기\n")


def test_lines_of_sections_read_before_are_backfilled_once(policy_conn, mk_doc):
    _, sec, text = mk_doc(text=LONG)
    policy_repo.set_section_status(policy_conn, sec["id"], "extracted")
    assert gate.backfill_seen_lines(policy_conn) == 20
    assert gate.backfill_seen_lines(policy_conn) == 0
    assert len(policy_repo.seen_line_hashes(policy_conn, gate.line_hashes(text))) == 20
