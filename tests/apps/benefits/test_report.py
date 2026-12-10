"""What 정부 혜택 tells the assistant (life.apps.benefits.report): the one shape every app reports in
(life.core.report). The assistant's pages and pushes are tested in tests/assistant/briefing."""

from __future__ import annotations

from datetime import timedelta

from life.apps.benefits import report, views
from life.apps.benefits.repo import member as benefit_repo
from life.core.context import Ctx


def ctx_of(me_conn, policy_conn, **more) -> Ctx:
    return Ctx(me=me_conn, member_id=1, _policy=policy_conn, **more)


def test_the_report_carries_todays_briefing_as_rows_numbers_and_dates(me_conn, policy_conn, seeded_briefing):
    r = report.build(ctx_of(me_conn, policy_conn))
    assert r.app.key == "benefits" and r.app.url == "/benefits" and not r.app.made
    head = r.tiles[0]
    assert (head.label, head.value, head.url, head.tone) == ("확인할 혜택", 3, "/benefits", "ok")
    rows = r.styled("row")
    assert r.count == len(rows) == 4 and head.sub == "정부 혜택 · 4건"
    first = next(n for n in rows if n.url == f"/items/{seeded_briefing['item_id']}")
    assert (first.title, first.body, first.due) == ("월세 세액공제를 신청하세요", "월세액 세액공제", seeded_briefing["due"])
    assert (first.badge, first.tone) == ("해당", "ok")
    by_title = {n.title: n for n in rows}
    assert (by_title["새 제도 안내"].badge, by_title["새 제도 안내"].kind) == ("새로", "new")
    assert (by_title["바뀐 제도"].badge, by_title["바뀐 제도"].tone) == ("바뀜", "blue")
    assert (by_title["불확실한 제도"].badge, by_title["불확실한 제도"].tone) == ("불확실", "warn")
    assert {t.label: t.value for t in r.facts} == {"기한 가까움": 1, "새로": 1, "바뀜": 1}
    callout = r.styled("callout")[0]
    assert (callout.title, callout.body, callout.url) == ("답을 기다리는 질문이 2건 있어요.", "답하면 더 정확하게 판정해요.",
                                                         "/questions")
    coming = r.coming[0]
    assert len(r.coming) == 1 and coming.key == f"i{seeded_briefing['item_id']}-due-{seeded_briefing['due']}"
    assert (coming.title, coming.source, coming.remind) == ("월세 세액공제를 신청하세요", "정부 혜택 · 신청 기한", False)
    assert r.empty == report.NOTHING_TO_CHECK and r.note == ""


def test_without_a_briefing_it_says_so_and_an_older_one_is_marked(me_conn, policy_conn, seeded):
    r = report.build(ctx_of(me_conn, policy_conn))
    assert r.empty == report.NO_BRIEFING and r.count == 0 and r.tiles[0].value == 0 and not r.notices
    assert r.digest is None and r.badge == 0 and [t.label for t in r.tiles] == ["확인할 혜택"]
    body = {"sections": [{"id": "new", "entries": [{"item_id": seeded["item_id"], "title": "옛 항목",
                                                    "headline": "옛 브리핑 항목"}]}]}
    benefit_repo.save_briefing(me_conn, day="2026-11-30", kind="daily", title="11월 30일 브리핑", body=body,
                               entry_count=1, notify_count=0)
    r = report.build(ctx_of(me_conn, policy_conn))
    assert "11월 30일 것을 보여드려요" in r.note and [n.title for n in r.styled("row")] == ["옛 브리핑 항목"]
    assert r.digest is None  # only today's briefing is pushed


def test_its_part_of_the_morning_push_is_todays_briefing_until_it_is_pushed(me_conn, policy_conn, seeded_briefing):
    ctx = ctx_of(me_conn, policy_conn)
    digest = report.build(ctx).digest
    assert digest.head == "확인할 혜택 3건"
    assert digest.lines == ["D-5 · 월세 세액공제를 신청하세요", "새로 · 새 제도 안내", "바뀜 · 바뀐 제도"]
    assert report.build(ctx_of(me_conn, policy_conn, today=ctx.today + timedelta(days=1))).digest is None
    digest.sent()
    assert benefit_repo.get_briefing_by_id(me_conn, seeded_briefing["id"])["pushed_at"]
    assert report.build(ctx).digest is None  # said once


def test_what_waits_for_the_member_shows_as_a_tile_a_banner_and_a_note(me_conn, policy_conn, seeded, monkeypatch,
                                                                    enough_profile):
    benefit_repo.open_question(me_conn, text="전입신고를 했나요?")
    monkeypatch.setattr(views, "pending_count", lambda p, m: 3)
    ctx = ctx_of(me_conn, policy_conn)
    soon = (ctx.today + timedelta(days=3)).isoformat()
    benefit_repo.set_item_state(me_conn, seeded["item_id"], "using", until_day=soon)
    r = report.build(ctx)
    assert [(t.label, t.value, t.url) for t in r.tiles[1:]] == [("질문", 1, "/questions")]
    assert (r.badge, r.badge_label, r.tiles[0].sub) == (1, "질문 1개", "질문 1개 기다림")
    assert [n.title for n in r.styled("banner")] == ["아직 판정하지 않은 항목이 3건 있어요. 평일 새벽 매일 실행 때 판정해요."]
    note = r.styled("note")[0]
    assert (note.title, note.url) == ("쓰고 있는 혜택 중 살펴볼 것 1건", "/wallet")
    ending = r.coming[0]
    assert ending.key == f"i{seeded['item_id']}-end-{soon}" and ending.source == "정부 혜택 · 쓰는 기간 끝남"
    assert ending.title == "월세액 세액공제" and ending.date == soon


def test_the_chat_is_told_of_the_benefits_by_number(me_conn, policy_conn, seeded_briefing):
    ctx = ctx_of(me_conn, policy_conn)
    lines = report.build(ctx).context.split("\n")
    assert lines[0] == report.CONTEXT_HEAD and "benefit.state" in lines[0] and len(lines) == 5
    due = seeded_briefing["due"]
    assert lines[1] == f"- [혜택 {seeded_briefing['item_id']}] 월세 세액공제를 신청하세요 (월세액 세액공제) | 해당 | {due}까지"
    assert lines[2:] == ["- [혜택 202] 바뀐 제도 | 해당", "- [혜택 201] 새 제도 안내 (새 제도) | 해당",
                         "- [혜택 203] 불확실한 제도 (월세액 세액공제) | 불확실"]
    # a benefit marked as in use is listed too, with the day it ends
    until = (ctx.today + timedelta(days=40)).isoformat()
    benefit_repo.set_item_state(me_conn, seeded_briefing["item_id"], "using", until_day=until)
    lines = report.build(ctx).context.split("\n")
    assert lines[-2:] == [report.CONTEXT_USING, f"- [혜택 {seeded_briefing['item_id']}] 월세액 세액공제 | {until}까지"]


def test_with_no_benefit_to_name_the_chat_is_told_nothing(me_conn, policy_conn, seeded):
    assert report.build(ctx_of(me_conn, policy_conn)).context is None
