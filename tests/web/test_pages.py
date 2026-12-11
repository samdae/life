"""Every HTML page, with seeded data and with empty data; escaping; PWA files."""

from __future__ import annotations

import hashlib
import os
import re
import struct
from datetime import timedelta
from pathlib import Path

import pytest

from life.core.config import today_local
from tests.support.web import has_tag
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.assistant.chat import repo as chat_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core.profile import fields
from life import boot
from life.apps.benefits import views as benefit_views
from life.apps.benefits.repo import member as benefit_member_repo
from life.apps.benefits.repo import runs as benefit_runs_repo
from life.core.web import server
from life.core.web import fmt

ALL_PAGES = ["/", "/briefing", "/benefits", "/questions", "/profile", "/ask", "/filtered", "/settings",
             "/wallet", "/apps"]


def _text(html: str) -> str:
    """Visible text with tags removed and entities left as they are."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# --- empty data ---------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ALL_PAGES)
def test_every_page_renders_with_empty_data(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert "<html lang=\"ko\" data-nav=" in r.text
    assert 'name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"' in r.text


def test_empty_briefing_page_guides_the_user(client):
    html = client.get("/briefing").text
    assert "아직 혜택 브리핑이 없어요" in html and "가까운 날짜에 할 일이 없어요" in html
    assert 'href="/profile"' in html and "먼저 내 정보를 채워 주세요" in html
    assert 'href="/settings#run"' not in html and "평일 새벽 매일 실행" in html
    assert "아직 만든 앱이 없어요" in html
    html = client.get("/benefits").text
    assert "아직 혜택 브리핑이 없어요" in html and 'href="/settings#run"' not in html
    assert "먼저 내 정보를 채워 주세요" in html


def test_empty_questions_page(client):
    assert "지금 답할 질문이 없어요" in client.get("/questions").text


def test_empty_ask_page(client):
    assert "아직 물어본 내용이 없어요" in client.get("/ask").text


def test_empty_filtered_and_settings_pages(client, me_conn):
    assert "걸러낸 항목이 아직 없어요" in client.get("/filtered").text
    html = client.get("/settings").text
    assert "아직 실행 기록이 없어요" in html
    assert "알림 켜기" in html and "지금 실행" not in html and "평일 새벽 3시에 새 자료를 모아 읽고, 5시에 혜택을 판정해요" in html
    assert html.index('id="h-me">내 정보') < html.index("알림 켜기")  # 내 정보 comes first
    assert 'href="/profile"' in html and "아직 비어 있어요" in html
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990, "marital_status": "기혼"})
    assert re.search(r"\d+개 중 2개 채움", client.get("/settings").text)


def test_empty_profile_page_has_hint_and_every_field(client):
    html = client.get("/profile").text
    assert "아직 입력한 정보가 없어요" in html
    keys = re.findall(r'data-field="" data-key="([a-z_]+)"', html)
    assert keys == [f.key for f in fields.INPUT_FIELDS]
    for _key, label in fields.GROUPS:
        assert label in html


def test_unknown_page_is_a_friendly_404(client):
    r = client.get("/nothing-here")
    assert r.status_code == 404
    assert "찾을 수 없어요" in r.text
    assert client.get("/items/999").status_code == 404
    assert client.get("/briefings").status_code == 404  # no past-briefing pages (2026-12-08)


# --- briefing -----------------------------------------------------------------------------------


def test_briefing_page_with_entries_in_several_sections(client, seeded_briefing):
    html = client.get("/benefits").text
    # Tiers first (not graded yet counts as grade 1), the stored sections only give the badges.
    titles = ["나한테 해당하는 것", "해당할 수도 있는 것"]
    positions = [html.index(t) for t in titles]
    assert positions == sorted(positions)
    assert "챙겨볼 만한 것" not in html and "기한이 가까운 것" not in html  # empty tiers are hidden
    assert '<h3 class="cat-head">세금' in html and '<h3 class="cat-head">기타' in html
    assert html.index('class="cat-head">세금') < html.index("월세 세액공제를 신청하세요")
    for text in ("월세 세액공제를 신청하세요", "새 제도 안내", "바뀐 제도", "불확실한 제도",
                 "월세로 거주 중이라 해당돼요", "한도가 늘었어요", "계약서를 제출하세요",
                 "임대차계약서"):
        assert text in html, text
    for badge in ("불확실", "미확정", "원문 확인 필요", "전년도 자료", "재판정 대기", "새로", "바뀜"):
        assert badge in html, badge
    summary = _text(html.split('class="brief-summary"', 1)[1].split("</p>", 1)[0])
    assert "기한 가까움 1" in summary and "새로 1" in summary and "바뀜 1" in summary
    assert "D-5" in html
    assert html.count("신청함") >= 4 and html.count("관심 없음") >= 4 and html.count("나중에") >= 4
    assert f'href="/items/{seeded_briefing["item_id"]}"' in html
    assert "답을 기다리는 질문이 2건" in html
    today = today_local()
    assert f"{today.month}월 {today.day}일 브리핑" in html
    assert "먼저 내 정보를 채워 주세요" in html  # the profile is still empty


def test_briefing_hides_handled_items(client, me_conn, seeded_briefing):
    item_id = seeded_briefing["item_id"]
    benefit_repo.set_item_state(me_conn, item_id, "done")
    html = client.get("/benefits").text
    assert "월세 세액공제를 신청하세요" not in html
    assert "처리했거나 미룬 항목 1건은 숨겼어요" in html
    benefit_repo.set_item_state(me_conn, item_id, "later",
                           snooze_until=(today_local() + timedelta(days=2)).isoformat())
    assert "월세 세액공제를 신청하세요" not in client.get("/benefits").text
    benefit_repo.set_item_state(me_conn, item_id, "later",
                           snooze_until=(today_local() - timedelta(days=1)).isoformat())
    assert "월세 세액공제를 신청하세요" in client.get("/benefits").text


def test_pending_banner_follows_the_wrapper(client, me_conn, seeded_briefing, monkeypatch, enough_profile):
    monkeypatch.setattr(benefit_views, "pending_count", lambda p, m: 3)
    html = client.get("/briefing").text
    assert "아직 판정하지 않은 항목이 3건 있어요. 평일 새벽 매일 실행 때 판정해요." in html
    assert "지금 판정" not in html and "data-run-steps" not in html  # judging runs only at dawn
    monkeypatch.setattr(benefit_views, "pending_count", lambda p, m: 0)
    assert "아직 판정하지 않은" not in client.get("/briefing").text
    assert "먼저 내 정보를 채워 주세요" not in client.get("/briefing").text
    assert "넘게 채우면 혜택을 찾기 시작해요" not in client.get("/briefing").text


def test_under_30_percent_no_benefit_search_is_offered(client, me_conn, seeded_briefing, monkeypatch):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990})
    monkeypatch.setattr(benefit_views, "pending_count", lambda p, m: 3)
    for path in ("/briefing", "/benefits", "/apps"):
        html = client.get(path).text
        assert "30% 넘게 채우면 혜택을 찾기 시작해요" in html, path
        assert "아직 판정하지 않은" not in html, path


def test_briefing_falls_back_to_latest(client, me_conn, seeded):
    body = {"sections": [{"id": "new", "title": "새로 해당되는 것",
                          "entries": [{"item_id": seeded["item_id"], "title": "옛 항목",
                                       "headline": "옛 브리핑 항목", "why": "이유"}]}]}
    benefit_repo.save_briefing(me_conn, day="2026-11-30", kind="daily", title="11월 30일 브리핑",
                          body=body, entry_count=1, notify_count=0)
    html = client.get("/benefits").text
    assert "오늘 혜택 브리핑은 아직 없어서 11월 30일 것을 보여드려요" in html
    assert "옛 브리핑 항목" in html


def test_no_past_briefings_anywhere(client, me_conn, seeded_briefing):
    # Nobody compares one day's list with another's, so past briefings have no page (2026-12-08).
    # A weekly row left in the database is not shown either.
    benefit_repo.save_briefing(me_conn, day=today_local().isoformat(), kind="weekly", title="주간",
                          body={"sections": [{"id": "filtered", "title": "걸러낸 것", "entries": [
                              {"item_id": 5, "title": "걸러낸 제도", "why": "나이가 맞지 않아요"}]}]},
                          entry_count=1, notify_count=0)
    for path in ("/briefings", f"/briefings/{seeded_briefing['id']}"):
        assert client.get(path).status_code == 404, path
    for path in ("/briefing", "/settings"):
        html = client.get(path).text
        assert "지난 브리핑" not in html and 'href="/briefings' not in html, path
    assert "걸러낸 제도" not in client.get("/benefits").text


def test_headline_is_escaped(client, me_conn, seeded):
    evil = "<script>alert(1)</script>"
    body = {"sections": [{"id": "new", "title": "새로 해당되는 것", "entries": [
        {"item_id": seeded["item_id"], "title": "<b>굵게</b>", "headline": evil,
         "why": "\"><img src=x onerror=alert(2)>", "todo": [{"text": evil, "due": None,
                                                           "documents": [evil]}]}]}]}
    benefit_repo.save_briefing(me_conn, day=today_local().isoformat(), kind="daily", title="브리핑",
                          body=body, entry_count=1, notify_count=1)
    html = client.get("/benefits").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>굵게</b>" not in html
    assert "<img src=x" not in html


def test_a_long_category_folds_after_five_entries(client, me_conn, seeded):
    entries = [{"item_id": seeded["item_id"], "title": f"혜택{n:02d}", "headline": f"혜택{n:02d} 신청",
                "why": "해당", "todo": []} for n in range(8)]
    body = {"sections": [{"id": "new", "title": "새로 해당되는 것", "entries": entries}]}
    benefit_repo.save_briefing(me_conn, day=today_local().isoformat(), kind="daily", title="브리핑",
                          body=body, entry_count=8, notify_count=8)
    html = client.get("/benefits").text
    head, folded = html.split("<details class=\"fold\" data-more=\"\">", 1)
    assert "세금 3건 더 보기" in folded
    assert "혜택04 신청" in head and "혜택05 신청" not in head
    assert all(f"혜택{n:02d} 신청" in folded for n in (5, 6, 7))


# --- item ---------------------------------------------------------------------------------------


def test_item_page_shows_everything(client, me_conn, seeded):
    item_id = seeded["item_id"]
    benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="해당",
                       stage="llm", why="월세로 살고 있어요", headline="월세 공제 대상",
                       todo=[{"text": "서류 내기", "due": "2026-12-31", "documents": ["등본"],
                              "unverified": False}],
                       missing=[{"field": None, "question": "전입신고를 했나요?"}])
    html = client.get(f"/items/{item_id}").text
    text = _text(html)
    for expected in ("월세액 세액공제", "월세를 내는 근로자에게 세액공제를 줍니다", "월세로 사는 근로자",
                     "월세로 거주할 것", "전입신고를 마칠 것", "월세의 15%를 공제", "연 1,000만원",
                     "임대차계약서 사본 제출", "주민등록등본", "공제율이 오릅니다",
                     "함께 볼 변경·보충", "개정안 보도자료", "한도가 늘어납니다",
                     "두번째 보도자료", "시행일이 앞당겨집니다", "근거 인용", "월세액의 100분의 15",
                     "원문에서 확인함", "원문에서 못 찾음", "연말정산 안내", "국세청",
                     "변경 이력", "버전 2", "한도 정보가 보강됐어요", "처음 등록",
                     "내 판정", "월세 공제 대상", "월세로 살고 있어요", "전입신고를 했나요?",
                     "이 항목에 대해 물어보기", "시행중", "마지막 확인"):
        assert expected in text, expected
    assert "12월 31일" in text and "D-" in text
    assert "미확정" in text  # the unconfirmed amendment
    assert "원문 확인 필요" in text  # the condition whose quote is not verified
    assert text.index("시행일이 앞당겨집니다") < text.index("한도가 늘어납니다")  # newest first
    assert 'href="https://example.test/guide"' in html
    assert 'rel="noopener noreferrer"' in html
    assert "javascript:" not in html
    assert "data-ask-form" in html and f'data-item-id="{item_id}"' in html


def test_item_page_marks_stale_verdict_and_state(client, me_conn, seeded):
    item_id = seeded["item_id"]
    benefit_repo.save_match(me_conn, item_id=item_id, item_version=1, profile_hash="h", verdict="불확실",
                       stage="llm", why="오래된 판정")
    benefit_repo.set_item_state(me_conn, item_id, "done")
    html = client.get(f"/items/{item_id}").text
    assert "재판정 대기" in html and "오래된 판정" in html
    assert "신청했다고 표시했어요" in html and "표시 지우기" in html


def test_item_page_marks_verdict_the_profile_has_moved_past(client, me_conn, seeded):
    item_id = seeded["item_id"]
    profile_repo.set_profile_values(me_conn, {"monthly_rent": 500000})
    benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="해당",
                       stage="llm", why="월세를 내고 있어요", deps={"monthly_rent": 500000})
    assert "재판정 대기" not in client.get(f"/items/{item_id}").text
    profile_repo.set_profile_values(me_conn, {"monthly_rent": 700000})
    assert "재판정 대기" in client.get(f"/items/{item_id}").text


def test_item_text_is_escaped(client, policy_conn, seeded):
    from life.apps.benefits.repo import policy as repo

    item = repo.get_item(policy_conn, seeded["item_id"])
    evil = "<script>alert('x')</script>"
    repo.update_item(policy_conn, item["id"], title=evil, aliases=[], summary=evil, kind="rule",
                     status="시행중", confirmed=True, effective_from=None, effective_to=None,
                     tax_year=None, basis_note=None, as_of="2026-11-01",
                     body={**item["body"], "audience": evil}, document_id=seeded["doc_id"],
                     section_id=None, change_summary=evil)
    html = client.get(f"/items/{item['id']}").text
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html


# --- questions ----------------------------------------------------------------------------------


def test_questions_page_inputs_match_field_types(client, me_conn, seeded):
    benefit_repo.open_question(me_conn, text="월세는 얼마인가요?", field_key="monthly_rent",
                          why="월세 공제", item_id=seeded["item_id"])
    benefit_repo.open_question(me_conn, text="결혼하셨나요?", field_key="marital_status")
    benefit_repo.open_question(me_conn, text="주택청약을 넣고 계신가요?", field_key="housing_subscription_account")
    benefit_repo.open_question(me_conn, text="전입신고를 하셨나요?")
    html = client.get("/questions").text
    assert html.count("data-question-id") == 4
    assert 'name="q' in html
    assert "월세는 얼마인가요?" in html and "월세액 세액공제" in html
    assert 'inputmode="numeric"' in html  # money
    assert "<select" in html and "미혼" in html  # choice
    assert 'type="radio"' in html and "아니오" in html  # bool
    assert 'data-type="freetext"' in html  # free text
    assert "건너뛰기" in html and "저장" in html
    assert "<option value=\"\">선택하세요</option>" in html  # a question has no "모름" choice


def test_questions_page_shows_pending_banner(client, me_conn, monkeypatch, enough_profile):
    monkeypatch.setattr(benefit_views, "pending_count", lambda p, m: 2)
    assert "아직 판정하지 않은 항목이 2건 있어요" in client.get("/questions").text


# --- profile ------------------------------------------------------------------------------------


def test_profile_form_is_generated_by_field_type(client, me_conn):
    profile_repo.set_profile_values(me_conn, {
        "monthly_rent": 1200000, "birth_year": 1990, "gender": "여성", "disabled_self": False,
        "employment_types": ["정규직 근로자"], "children_birth_years": [],
        "job_start_date": "2020-03-02", "expected_birth_month": "2027-04", "focus_note": "월세"})
    html = client.get("/profile").text
    assert 'value="1,200,000"' in html  # money shown with separators
    assert has_tag(html, "input", name="f-birth_year", type="number")
    assert has_tag(html, "input", name="f-job_start_date", type="date", value="2020-03-02")
    assert has_tag(html, "input", name="f-expected_birth_month", type="month", value="2027-04")
    assert has_tag(html, "option", value="여성", selected=True)
    assert '<option value="">모름</option>' in html
    assert has_tag(html, "input", name="f-disabled_self", value="false", checked=True)
    assert has_tag(html, "input", name="f-employment_types", value="정규직 근로자", checked=True)
    assert "자녀 없음" in html and has_tag(html, "input", data_none_toggle=True, checked=True)
    assert "<textarea" in html and "월세</textarea>" in html
    assert "아직 입력한 정보가 없어요" not in html
    assert "3/6" in html  # per-group counters: 3 of the 6 basic fields are filled in


# --- ask ----------------------------------------------------------------------------------------


def test_ask_page_lists_asks_with_citations(client, me_conn, seeded):
    item_id = seeded["item_id"]
    queued = chat_repo.create_ask(me_conn, "대기 중인 질문")
    running = chat_repo.create_ask(me_conn, "진행 중인 질문")
    chat_repo.claim_next_ask(me_conn)  # moves the oldest (queued) to running
    done = chat_repo.create_ask(me_conn, "끝난 질문", item_id=item_id)
    chat_repo.claim_next_ask(me_conn)
    chat_repo.claim_next_ask(me_conn)
    chat_repo.finish_ask(me_conn, done, answer={
        "answer": "네, 받을 수 있어요.\n서류를 내세요.", "uncertain": True,
        "citations": [
            {"file": "sources/1.txt", "quote": "월세액의 100분의 15", "verified": True,
             "doc_title": "연말정산 안내", "doc_url": "https://example.test/guide"},
            {"file": "sources/9.txt", "quote": "지어낸 문장", "verified": False,
             "doc_title": "", "doc_url": ""}],
        "missing": [{"field": None, "question": "월세 계약서가 있나요?"}],
        "followups": ["한도는 얼마인가요?"]})
    failed = chat_repo.create_ask(me_conn, "실패한 질문")
    chat_repo.claim_next_ask(me_conn)
    chat_repo.finish_ask(me_conn, failed, error="답을 만들지 못했어요. 다시 시도하세요.")
    assert queued and running
    html = client.get("/ask").text
    for expected in ("대기 중인 질문", "진행 중인 질문", "끝난 질문", "실패한 질문",
                     "네, 받을 수 있어요.", "월세액의 100분의 15", "원문에서 확인함",
                     "원문에서 못 찾음", "지어낸 문장", "확실하지 않아요", "월세 계약서가 있나요?",
                     "한도는 얼마인가요?", "답을 만들지 못했어요. 다시 시도하세요.", "월세액 세액공제"):
        assert expected in html, expected
    assert html.count('data-status="running"') >= 1
    assert 'data-followup="한도는 얼마인가요?"' in html
    assert 'href="https://example.test/guide"' in html
    assert "data-ask-form" in html


def test_ask_page_prefills_item(client, seeded):
    html = client.get(f"/ask?item={seeded['item_id']}").text
    assert f'data-item-id="{seeded["item_id"]}"' in html
    assert "에 대해 묻는 중이에요" in html


def test_ask_answer_is_escaped(client, me_conn):
    ask_id = chat_repo.create_ask(me_conn, "<i>질문</i>")
    evil = "<script>alert(1)</script>"
    chat_repo.finish_ask(me_conn, ask_id, answer={
        "answer": evil, "uncertain": False, "missing": [{"field": None, "question": evil}],
        "followups": [evil],
        "citations": [{"file": "a", "quote": evil, "verified": True, "doc_title": evil,
                       "doc_url": "javascript:alert(1)"}]})
    html = client.get("/ask").text
    assert "<script>alert(1)</script>" not in html
    assert "<i>질문</i>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert 'href="javascript:' not in html


def test_ask_answer_shows_marked_phrases_in_bold(client, me_conn):
    ask_id = chat_repo.create_ask(me_conn, "질문")
    chat_repo.finish_ask(me_conn, ask_id, answer={
        "answer": "**계약서 사본**을 챙기세요.\n**<b>굵게</b>** 그리고 2 ** 3 ** 4, 짝 없는 ** 표시",
        "uncertain": False, "missing": [], "followups": [], "citations": []})
    html = client.get("/ask").text
    assert "<strong>계약서 사본</strong>을 챙기세요." in html
    assert "<strong>&lt;b&gt;굵게&lt;/b&gt;</strong>" in html and "<b>굵게</b>" not in html
    assert "2 ** 3 ** 4, 짝 없는 ** 표시" in html  # marks that enclose nothing stay as they are


# --- filtered and settings ----------------------------------------------------------------------


def test_filtered_page_lists_current_non_matches(client, me_conn, seeded):
    item_id = seeded["item_id"]
    benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="비해당",
                       stage="prefilter", why="나이 조건에 맞지 않아요", importance=3)
    benefit_repo.save_match(me_conn, item_id=555, item_version=1, profile_hash="h", verdict="비해당",
                       stage="prefilter", why="사라진 항목의 이유", importance=3)
    html = client.get("/filtered").text
    assert "월세액 세액공제" in html and "나이 조건에 맞지 않아요" in html
    assert "사라진 항목의 이유" not in html


def test_settings_page_shows_runs(client, me_conn):
    ok = runs_repo.start_run(me_conn, "daily")
    runs_repo.finish_run(me_conn, ok, status="ok", stats={"match": {"judged": 3}})
    bad = runs_repo.start_run(me_conn, "daily")
    runs_repo.finish_run(me_conn, bad, status="error", error="<b>연결 실패</b>")
    html = client.get("/settings").text
    assert "완료" in html and "오류" in html and "연결 실패" in html
    assert "<b>연결 실패</b>" not in html
    assert '"judged": 3' in html  # the JSON of the stats, as text
    runs_repo.start_run(me_conn, "daily")
    html = client.get("/settings").text
    assert "지금 실행 중이에요" in html and "data-running" not in html  # no 지금 실행 panel any more


def test_every_page_has_the_floating_tab_bar(client):
    html = client.get("/briefing").text
    nav = html[html.index('<nav class="tabbar"'):html.index("</nav>")]
    labels = re.findall(r"<span>([^<]+)</span>", nav)
    assert labels == ["홈", "브리핑", "설정"]
    assert 'href="/chat" class="tab-chat" aria-label="채팅"' in nav  # the round chat button
    assert nav.count("<svg") == 4
    assert 'aria-current="page"' in nav


def test_login_page_has_no_tab_bar(anon_client):
    html = anon_client.get("/login").text
    assert "tabbar" not in html and "비밀번호" in html


# --- PWA files ----------------------------------------------------------------------------------


def test_manifest(anon_client):
    r = anon_client.get("/manifest.webmanifest")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/manifest+json")
    data = r.json()
    assert data["name"] == "life" and data["display"] == "standalone" and data["start_url"] == "/"
    assert {i["sizes"] for i in data["icons"]} == {"192x192", "512x512", "any"}
    assert {i.get("purpose", "any") for i in data["icons"]} == {"any", "maskable"}
    for icon in data["icons"]:
        assert anon_client.get(icon["src"]).status_code == 200


def test_the_manifest_colours_the_phone_bars_like_the_page_bottom(anon_client, client, me_conn):
    from life.core.db import kv
    from life.core.web.server import KV_THEME

    def colours(c, **headers):
        r = c.get("/manifest.webmanifest", headers=headers)
        assert r.status_code == 200 and "Sec-CH-Prefers-Color-Scheme" in r.headers["vary"]
        data = r.json()
        assert data["theme_color"] == data["background_color"]
        assert data["color_scheme_dark"]["theme_color"] == "#0e1719"
        return data["theme_color"]

    assert anon_client.get("/login").headers["accept-ch"] == "Sec-CH-Prefers-Color-Scheme"
    assert colours(anon_client) == "#0e1719"  # nothing known: dark
    assert colours(anon_client, **{"Sec-CH-Prefers-Color-Scheme": '"light"'}) == "#e9f1ee"
    assert colours(client, **{"Sec-CH-Prefers-Color-Scheme": '"dark"'}) == "#0e1719"  # 폰 설정 따르기
    kv.set(me_conn, KV_THEME, "light")
    assert colours(client, **{"Sec-CH-Prefers-Color-Scheme": '"dark"'}) == "#e9f1ee"  # the member chose light


def test_service_worker(anon_client):
    r = anon_client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["service-worker-allowed"] == "/"
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["content-type"].startswith("text/javascript")
    assert "push" in r.text and "notificationclick" in r.text


def test_icons_are_png_files_of_the_right_size(anon_client):
    for size in (192, 512):
        data = anon_client.get(f"/static/icons/icon-{size}.png").content
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        width, height = struct.unpack(">II", data[16:24])
        assert (width, height) == (size, size)


def test_the_favicon_and_the_notification_badge(anon_client):
    r = anon_client.get("/favicon.ico")
    assert r.status_code == 200 and r.content[:4] == b"\x00\x00\x01\x00"
    badge = anon_client.get("/static/icons/badge-96.png").content
    assert badge[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", badge[16:24]) == (96, 96)
    assert badge[25] == 6  # RGBA: Android draws the small icon from its alpha
    sw = anon_client.get("/sw.js").text
    assert "/static/icons/badge-96.png" in sw and "/static/icons/icon-192.png" in sw


def test_page_links_manifest_with_credentials(client):
    html = client.get("/briefing").text
    assert '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">' in html


def test_pages_link_static_files_by_a_hash_of_their_content(client):
    html = client.get("/briefing").text
    links = re.findall(r'"(/static/[^"]+)"', html)
    assert links and all(re.search(r"\?v=[0-9a-f]{10}$", link) for link in links), links
    style = next(link for link in links if link.startswith("/static/style.css?"))
    digest = hashlib.sha256(server.static_path("style.css").read_bytes()).hexdigest()[:10]
    assert style == f"/static/style.css?v={digest}"
    assert client.get(style).headers["content-type"].startswith("text/css")


def test_a_changed_static_file_gets_a_new_address(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATIC_DIRS", [tmp_path])
    monkeypatch.setattr(server, "_STATIC_VERSIONS", {})
    target = tmp_path / "x.css"
    target.write_text("a {}", encoding="utf-8")
    first = server.static_url("x.css")
    target.write_text("b {}", encoding="utf-8")
    os.utime(target, ns=(target.stat().st_atime_ns, target.stat().st_mtime_ns + 1_000_000))
    second = server.static_url("x.css")
    assert first != second and second.startswith("/static/x.css?v=")
    assert server.static_url("missing.js") == "/static/missing.js"


def test_templates_never_name_a_static_file_directly():
    templates = [t for folder in server.TEMPLATE_DIRS for t in folder.glob("*.html")]
    assert len(templates) >= 5  # base, react, error, login, setup...: fewer as the pages turn React
    for template in templates:
        assert '"/static/' not in template.read_text(encoding="utf-8"), template.name


def test_static_javascript_has_a_script_content_type(anon_client):
    import life

    names = [path.name for path in Path(life.__file__).parent.rglob("static/*.js")]
    assert {"app.js", "life-ui.js", "life-react.js"} <= set(names)
    for name in names:
        r = anon_client.get(f"/static/{name}")
        assert r.status_code == 200, name
        assert r.headers["content-type"].startswith("text/javascript"), name
    assert anon_client.get("/static/style.css").headers["content-type"].startswith("text/css")


def test_javascript_sends_the_x_life_header_through_one_wrapper(anon_client):
    # the React pages ask through core/web/ui/life.ts, which calls Life.api (tests/web/test_page_scripts.py)
    scripts = {n: anon_client.get(f"/static/{n}").text
               for n in ("app.js", "motion.js", "sw.js", "life-ui.js", "life-react.js")}
    assert '"X-Life": "1"' in scripts["app.js"]
    for name, source in scripts.items():
        if name != "app.js":
            assert "fetch(" not in source, name


# --- formatting ---------------------------------------------------------------------------------


def test_korean_date_formats():
    today = today_local()
    same_year = today.replace(month=12, day=31)
    assert fmt.kdate(same_year.isoformat()) == "12월 31일"
    assert fmt.kdate("2031-01-05") == "2031년 1월 5일"
    assert fmt.kdate(None) == ""
    assert fmt.dday((today + timedelta(days=28)).isoformat()) == "D-28"
    assert fmt.dday(today.isoformat()) == "D-DAY"
    assert fmt.dday((today - timedelta(days=2)).isoformat()) == "D+2"
    assert fmt.dday("garbage") == ""
    assert fmt.dday_class((today + timedelta(days=2)).isoformat()) == "due-soon"
    assert fmt.dday_class((today + timedelta(days=10)).isoformat()) == "due-near"
    assert fmt.dday_class((today + timedelta(days=90)).isoformat()) == ""
    assert fmt.kdatetime("2026-12-02T22:30:00Z").endswith("07:30")  # Asia/Seoul is UTC+9
    assert fmt.safe_url("https://a.test/x") == "https://a.test/x"
    assert fmt.safe_url("javascript:alert(1)") == "#"
    assert fmt.safe_url(None) == "#"
    assert fmt.group_int(1200000) == "1,200,000"


# --- amendments, ended items, errors, start-up --------------------------------------------------


def test_item_page_shows_what_an_amendment_says(client, policy_conn, seeded):
    from life.apps.benefits.repo import policy as repo

    item = repo.get_item(policy_conn, seeded["item_id"])
    body = {**item["body"], "amendments": [{
        "document_id": seeded["doc_id"], "as_of": "2026-12-02", "doc_title": "기한 연장 보도자료",
        "doc_url": "https://example.test/extend", "change_summary": "제출 기한이 늦춰졌습니다",
        "confirmed": True, "effective_from": "2027-01-01", "effective_to": None,
        "actions": [{"text": "계약서를 늦춰진 기한까지 제출", "due": "2027-01-20", "due_text": None,
                     "documents": ["확정일자 받은 계약서"], "quote_verified": False}],
        "changes": [{"text": "기한이 1월 20일로 바뀝니다", "effective_from": None,
                     "quote_verified": True}],
    }]}
    repo.update_item(policy_conn, item["id"], title=item["title"], aliases=[],
                     summary=item["summary"], kind="rule", status="시행중", confirmed=True,
                     effective_from=None, effective_to=None, tax_year=None, basis_note=None,
                     as_of="2026-11-01", body=body, document_id=seeded["doc_id"], section_id=None,
                     change_summary="기한 연장")
    text = _text(client.get(f"/items/{item['id']}").text)
    for expected in ("기한 연장 보도자료", "제출 기한이 늦춰졌습니다", "계약서를 늦춰진 기한까지 제출",
                     "확정일자 받은 계약서", "기한이 1월 20일로 바뀝니다", "1월 20일", "1월 1일부터"):
        assert expected in text, expected


def test_ended_item_says_so(client, policy_conn, seeded):
    from life.apps.benefits.repo import policy as repo

    repo.end_item(policy_conn, seeded["item_id"], ended_at="2026-12-01", reason="기한이 지났습니다.")
    text = _text(client.get(f"/items/{seeded['item_id']}").text)
    assert "끝난 항목이에요" in text and "기한이 지났습니다." in text


def test_unhandled_error_gets_a_readable_answer_and_the_headers(client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("db is gone")

    monkeypatch.setattr(benefit_member_repo, "list_matches", boom)
    page = client.get("/filtered")
    assert page.status_code == 500 and "서버에서 오류가 났어요" in page.text
    assert "db is gone" not in page.text
    assert page.headers["content-security-policy"] == server.CSP
    assert page.headers["x-content-type-options"] == "nosniff"
    monkeypatch.setattr(benefit_runs_repo, "list_runs", boom)
    api = client.get("/api/run/status")
    assert api.status_code == 500 and api.json() == {"error": "서버에서 오류가 났어요."}
    assert api.headers["content-security-policy"] == server.CSP


def test_start_up_puts_back_questions_left_running(life_home, me_conn):
    from fastapi.testclient import TestClient

    ask_id = chat_repo.create_ask(me_conn, "서버가 꺼지기 전에 묻던 질문")
    chat_repo.claim_next_ask(me_conn)
    assert chat_repo.get_ask(me_conn, ask_id)["status"] == "running"
    with TestClient(boot.create_app()):
        pass
    assert chat_repo.get_ask(me_conn, ask_id)["status"] == "queued"


def test_settings_is_drawn_by_react_with_no_page_script(client):
    page = client.get("/settings").text
    for name in ("settings.js", "family.js", "suggest.js", "home-prefs.js", "apps-settings.js"):
        assert f"/static/{name}" not in page, name  # its cards are ui/*.section.tsx of their domains
    assert 'data-page="settings"' in page and 'id="theme"' in page and 'id="account"' in page
