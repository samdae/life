"""What 정부 혜택 hands over for 물어보기 (life.apps.benefits.ask): the items a question is about with
their texts, the title and page of what a question was asked about, and its own frame around the
asking page. The asking itself is the chat's: tests/assistant/chat/test_ask.py."""

from __future__ import annotations

from life.apps.benefits import ask, views
from life.apps.benefits.repo import member as benefit_repo
from life.core import registry
from life.core.context import Ctx

QUOTE = "월세액의 15%를 세액공제"


def ctx_of(me_conn, policy_conn) -> Ctx:
    return Ctx(me=me_conn, member_id=1, _policy=policy_conn)


def test_rank_for_question(policy_conn, put_item, extracted):
    a = put_item(extracted())
    put_item(extracted(title="아동수당 지급 제도", summary="아동에게 지급한다"), url="https://x/b")
    ranked = ask.rank_for_question(policy_conn, "월세 세액공제 받을 수 있나요", limit=5)
    assert ranked[0]["id"] == a["id"]
    assert ask.rank_for_question(policy_conn, "월세 세액공제", limit=0) == []
    assert ask.rank_for_question(policy_conn, "zzzzqqqq", limit=5) == []


def test_rank_finds_official_name_for_everyday_word(policy_conn, put_item, extracted):
    pension = put_item(extracted(title="연금계좌 세액공제", summary="퇴직연금과 연금저축 납입액을 세액공제한다"),
                       url="https://x/p")
    put_item(extracted(title="아동수당 지급 제도", summary="아동에게 지급한다"), url="https://x/b")
    assert "연금계좌" in ask.search_words("IRP 들어야 해?")
    assert ask.search_words("아동수당 얼마야") == "아동수당 얼마야"
    ranked = ask.rank_for_question(policy_conn, "IRP 뭐부터 해야 해?", limit=5)
    assert ranked and ranked[0]["id"] == pension["id"]


def test_the_item_asked_about_comes_first_then_the_closest_ones(policy_conn, me_conn, put_item, extracted):
    item = put_item(extracted(), title="월세 안내 문서")
    other = put_item(extracted(title="아동수당 지급 제도", summary="아동에게 지급한다"), url="https://x/b")
    benefit_repo.save_match(me_conn, item_id=item["id"], item_version=1, profile_hash="h", verdict="해당",
                            stage="llm", why="이유", headline="신청")
    got = ask.context(ctx_of(me_conn, policy_conn), "아동수당 얼마나 받나요", {"item_id": item["id"]})
    assert got["focus"] == item["title"]
    first, second = got["sources"]
    assert first.key == item["key"] and second.key == other["key"]
    assert first.row["key"] == item["key"] and first.row["title"] == item["title"]
    assert first.row["my_verdict"] == {"verdict": "해당", "headline": "신청", "why": "이유"}
    assert second.row["my_verdict"] is None
    # the model reads `text`; a quote is checked against `full`, and names the document it is from
    assert first.text and QUOTE in first.full
    assert first.doc_of(QUOTE) == ("월세 안내 문서", "https://x/a")
    assert first.doc_of("원문에 없는 문장입니다") == ("월세 안내 문서", "https://x/a")  # its first document


def test_a_question_about_nothing_it_holds_gets_nothing(policy_conn, me_conn, put_item, extracted):
    put_item(extracted())
    ctx = ctx_of(me_conn, policy_conn)
    assert ask.context(ctx, "zzzzqqqq", None) is None
    assert ask.context(ctx, "zzzzqqqq", {"item_id": 999}) is None  # asked about an item that is gone
    got = ask.context(ctx, "월세 세액공제 받을 수 있나요")
    assert got["focus"] is None and len(got["sources"]) == 1


def test_subjects_are_its_items_with_their_title_and_page(policy_conn, me_conn, put_item, extracted):
    item = put_item(extracted())
    got = ask.subjects(ctx_of(me_conn, policy_conn), [item["id"], 999])
    assert got == {item["id"]: {"title": item["title"], "url": f"/items/{item['id']}"}}


def test_it_frames_the_asking_page_and_no_other(me_conn, policy_conn):
    assert views.frame("chat", None, me_conn) is None
    benefit_repo.open_question(me_conn, text="올해 이사할 계획이 있나요?")
    frame = views.frame("ask", None, me_conn)
    data = frame["frame"]  # what the React frame (apps/benefits/ui/sysapp.frame.tsx) reads
    assert data["name"] == "sysapp" and data["tab"] == "ask" and data["app"]["key"] == "benefits"
    assert data["questions"] == 1 and data["counts"] == {"benefits": 0, "using": 0} and data["back"] is None
    assert frame["shell"] == {"tab": "apps", "app_mode": True}


def test_the_registry_knows_what_it_offers():
    app = registry.get("benefits")
    assert app.answer_context is ask.context and app.subjects is ask.subjects and app.frame is views.frame
    assert [p.key for p in app.pages] == ["benefits", "wallet", "questions", "filtered"]
