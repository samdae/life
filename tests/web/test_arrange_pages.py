"""Two-level lists (tiers, then categories), left-out items, and button words (web)."""

from __future__ import annotations

import re
from datetime import timedelta

from life.core.config import today_local
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo

from tests.support.web import XLIFE, make_entry


def tags(**over):
    t = {"pattern": "once", "how": "", "until": None, "until_text": "", "basis": "mine", "money": True,
         "health": "none", "kind": "support", "interest": False}
    t.update(over)
    return t


def add_item(policy_conn, doc_id, title, *, field=None, status="시행중", confirmed=True, due_text=None):
    actions = ([{"text": "신청: 온라인", "due": None, "due_text": due_text, "documents": []}]
               if due_text else [])
    body = {"audience": "누구나", "conditions": [], "actions": actions, "changes": [], "amendments": [],
            "catalog": {"source": "gov24", "field": field}, "base": {"document_id": doc_id}}
    return policy_repo.insert_item(
        policy_conn, key=f"benefit.{title}", domain="benefit", kind="benefit", title=title, aliases=[],
        summary=title, status=status, confirmed=confirmed, effective_from=None, effective_to=None,
        tax_year=None, basis_note=None, as_of="2026-11-01", body=body, document_id=doc_id,
        section_id=None)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_briefing_is_tiers_then_categories_without_left_out_items(client, me_conn, policy_conn, seeded):
    doc = seeded["doc_id"]
    health = add_item(policy_conn, doc, "건강검진", field="보건·의료")
    living = add_item(policy_conn, doc, "긴급복지", field="생활안정")
    proposal = add_item(policy_conn, doc, "정부안 제도", field="생활안정", status="예고", confirmed=False)
    ended = add_item(policy_conn, doc, "지난 해외연수", field="고용·창업", due_text="2020. 3월")
    yearly = add_item(policy_conn, doc, "올해까지 지원", field="고용·창업",
                      due_text=f"{today_local().year}.01.01~{today_local().year}.12.31")
    today = today_local().isoformat()
    entries = [
        make_entry(seeded["item_id"], title="월세액 세액공제", headline="청약통장 해지 전 확인하세요",
                   tags=tags(kind="other")),
        make_entry(health, title="건강검진", headline="건강검진 받기",
                   tags=tags(basis="anyone", kind="duty")),                     # grade 2
        make_entry(living, title="긴급복지", headline="긴급복지 확인", verdict="불확실", tags=tags()),
        make_entry(proposal, title="정부안 제도", headline="정부안 안내", tags=tags()),
        make_entry(ended, title="지난 해외연수", headline="해외연수 신청", tags=tags()),
        make_entry(yearly, title="올해까지 지원", headline="올해 지원 신청", tags=tags()),
    ]
    body = {"day": today, "generated_at": "2026-12-08T00:00:00Z", "notify_count": 0, "open_questions": 0,
            "sections": [{"id": "ongoing", "title": "계속 해당되는 것", "entries": entries}]}
    benefit_repo.save_briefing(me_conn, day=today, kind="daily", title="오늘", body=body, entry_count=6,
                          notify_count=0)
    html = client.get("/benefits").text
    text = _text(html)
    order = [text.index(t) for t in ("나한테 해당하는 것", "해당할 수도 있는 것", "챙겨볼 만한 것")]
    assert order == sorted(order)
    mine = text[order[0]:order[1]]
    assert "세금" in mine and "고용·창업" in mine and "청약통장 해지 전 확인하세요" in mine
    assert "올해 지원 신청" in mine  # its period runs to the end of this year
    assert "생활안정" in text[order[1]:order[2]] and "긴급복지 확인" in text[order[1]:order[2]]
    assert "보건·의료" in text[order[2]:] and "건강검진 받기" in text[order[2]:]
    assert "정부안 안내" not in html and "해외연수 신청" not in html
    assert "아직 확정되지 않았거나 신청 기한이 지난 2건은 뺐어요" in text
    assert 'href="/filtered#left-out"' in html
    # the first button says what the item is
    assert 'data-done-note="확인했다고 표시했어요."' in html and ">확인함</button>" in html
    assert ">했어요</button>" in html and ">신청함</button>" in html
    assert "기한이 가까운 것" not in html and "계속 해당되는 것" not in html


def test_the_category_with_the_most_useful_entry_comes_first(client, me_conn, policy_conn, seeded):
    doc = seeded["doc_id"]
    culture = [add_item(policy_conn, doc, f"문화{k}", field="문화·환경") for k in range(3)]
    birth = add_item(policy_conn, doc, "첫만남이용권", field="임신·출산")
    today = today_local().isoformat()
    entries = [make_entry(i, title=f"문화{k}", headline=f"문화 행사{k}", importance=2, tags=tags())
               for k, i in enumerate(culture)]
    entries.append(make_entry(birth, title="첫만남이용권", headline="바우처 받기", importance=1, tags=tags()))
    body = {"day": today, "generated_at": "2026-12-08T00:00:00Z", "left_out": 2,
            "sections": [{"id": "new", "title": "새로 해당되는 것", "entries": entries}]}
    benefit_repo.save_briefing(me_conn, day=today, kind="daily", title="오늘", body=body, entry_count=4,
                          notify_count=0)
    html = client.get("/benefits").text
    assert html.index('class="cat-head">임신·출산') < html.index('class="cat-head">문화·환경')
    assert "신청 기한이 지난 2건은 뺐어요" in _text(html)  # counted when it was built


def test_filtered_page_folds_by_category_and_lists_what_the_briefing_left_out(client, me_conn, policy_conn,
                                                                              seeded):
    doc = seeded["doc_id"]
    a = add_item(policy_conn, doc, "농촌 지원", field="농림축산어업")
    b = add_item(policy_conn, doc, "출산 지원", field="임신·출산")
    c = add_item(policy_conn, doc, "출산 축하", field="임신·출산")
    proposal = add_item(policy_conn, doc, "정부안 제도", status="예고", confirmed=False)
    ended = add_item(policy_conn, doc, "지난 해외연수", field="고용·창업", due_text="2020. 3월")
    for item_id in (a, b, c):
        benefit_repo.save_match(me_conn, item_id=item_id, item_version=1, profile_hash="h", verdict="비해당",
                           stage="llm", why=f"이유{item_id}")
    for item_id in (proposal, ended):
        benefit_repo.save_match(me_conn, item_id=item_id, item_version=1, profile_hash="h", verdict="해당",
                           stage="llm", why="해당", headline=f"헤드라인{item_id}")
    html = client.get("/filtered").text
    text = _text(html)
    assert "모두 3건" in text
    assert text.index("임신·출산 2") < text.index("농림축산어업 1")  # the bigger category first
    assert html.count('<details class="group">') == 4  # two categories, two reasons
    assert "이유" + str(b) in html
    left = text[text.index("브리핑에서 뺀 것"):]
    assert "신청 기한 지남 1" in left and "확정 안 됨 1" in left
    assert "지난 해외연수" in left and "신청기한: 2020. 3월" in left and "정부안 제도" in left
    assert 'id="left-out"' in html


def test_wallet_groups_flagged_first_then_by_category(client, me_conn, policy_conn, seeded):
    doc = seeded["doc_id"]
    a = add_item(policy_conn, doc, "문화누리카드", field="문화·환경")
    b = add_item(policy_conn, doc, "교통비 지원", field="생활안정")
    for item_id in (a, b, seeded["item_id"]):
        benefit_repo.save_match(me_conn, item_id=item_id, item_version=1, profile_hash="h", verdict="해당",
                           stage="llm", why="해당")
    soon = (today_local() + timedelta(days=2)).isoformat()
    for item_id, until in ((a, None), (b, None), (seeded["item_id"], soon)):
        body = {"state": "using"} if until is None else {"state": "using", "until": until}
        assert client.post(f"/api/items/{item_id}/state", json=body, headers=XLIFE).status_code == 200
    text = _text(client.get("/wallet").text)
    heads = [text.index(t) for t in ("먼저 볼 것 1", "문화·환경 1", "생활안정 1")]
    assert heads[0] < min(heads[1:])
    assert text.index("월세액 세액공제") < heads[1]  # ending soon: in the first group


def test_item_page_button_and_state_words_follow_the_kind(client, me_conn, seeded):
    item_id = seeded["item_id"]
    mid = benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="해당",
                             stage="llm", why="확인", deps={}, headline="확인하세요")
    benefit_repo.set_match_tags(me_conn, mid, tags(kind="other"))
    page = client.get(f"/items/{item_id}").text
    assert ">확인함</button>" in page and "계속 쓰는 혜택이에요" not in page
    benefit_repo.set_item_state(me_conn, item_id, "done")
    assert "확인했다고 표시했어요." in client.get(f"/items/{item_id}").text
