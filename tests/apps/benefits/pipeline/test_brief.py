from datetime import date

import pytest

from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.pipeline.brief import build_briefing

D1, D2 = date(2026, 12, 3), date(2026, 12, 4)


@pytest.fixture
def mk(policy_conn, me_conn, put_item, extracted):
    n = {"i": 0}

    def make(title, verdict="해당", due=None, importance=2, deps=None, headline="행동하세요",
             todo=None, actions=None, judged=None, **kw):
        n["i"] += 1
        over = {"actions": actions} if actions is not None else {}
        item = put_item(extracted(title=title, summary=title, **over), url=f"https://x/{n['i']}")
        if todo is None:
            todo = [step(due)] if due else []
        benefit_repo.save_match(me_conn, item_id=item["id"], item_version=1, profile_hash="h",
                           verdict=verdict, stage="llm", why="이유", deps=deps or {},
                           headline=headline, todo=todo, importance=importance, **kw)
        if judged:
            me_conn.execute("UPDATE matches SET created_at=? WHERE item_id=?", (judged, item["id"]))
            me_conn.commit()
        return item

    return make


def step(due, text="할 일"):
    return {"text": text, "due": due, "documents": [], "unverified": False}


def action(due):
    return {"text": "신고", "due": due, "due_text": None, "documents": [], "quote": None}


def section(result, sid):
    return [s for s in result["body"]["sections"] if s["id"] == sid][0]["entries"]


def titles(result, sid):
    return [e["title"] for e in section(result, sid)]


def test_first_briefing_sections_and_sort(policy_conn, me_conn, mk):
    mk("가제도", due="2026-12-10", importance=2)
    mk("나제도", due="2026-12-05", importance=2)
    mk("다제도", due="2026-12-20")       # beyond urgent_days: not urgent
    mk("라제도", verdict="불확실")
    mk("마제도", verdict="비해당")
    mk("바제도", verdict="정보부족")
    mk("사제도", due="2026-12-02")       # past due: no due date
    r = build_briefing(policy_conn, me_conn, day=D1)
    assert r["title"] == "12월 3일 브리핑" and r["day"] == "2026-12-03"
    assert titles(r, "urgent") == ["나제도", "가제도"]
    assert titles(r, "new") == ["다제도", "라제도", "사제도"]
    assert [s["id"] for s in r["body"]["sections"]] == ["urgent", "new", "changed", "uncertain", "ongoing",
                                                         "reference"]
    assert section(r, "new")[0]["due"] == "2026-12-20" and section(r, "new")[2]["due"] is None
    assert r["entry_count"] == 5 and r["notify_count"] == 5
    saved = benefit_repo.get_briefing(me_conn, day="2026-12-03")
    assert saved["id"] == r["id"] and saved["entry_count"] == 5 and saved["body"] == r["body"]
    e = section(r, "urgent")[0]
    assert e["item_version"] == 1 and e["stale"] is False and e["headline"] == "행동하세요"
    assert e["todo"][0]["unverified"] is False and e["verdict"] == "해당"


def test_second_day_changed_ongoing_notify(policy_conn, me_conn, mk, extracted):
    a = mk("가제도", due="2026-12-10", importance=1)
    b = mk("나제도")
    c = mk("다제도", verdict="불확실")
    build_briefing(policy_conn, me_conn, day=D1)
    me_conn.execute("UPDATE briefings SET created_at='2026-12-03T00:00:00Z'")
    me_conn.commit()
    policy_repo.update_item(
        policy_conn, b["id"], title=b["title"], aliases=[], summary="s", kind="rule", status="시행중",
        confirmed=True, effective_from=None, effective_to=None, tax_year=2026, basis_note=None,
        as_of="2026-12-01", body=b["body"], document_id=b["body"]["base"]["document_id"],
        section_id=None, change_summary="공제율이 바뀌었다")
    d = mk("라제도")
    benefit_repo.open_question(me_conn, text="새 질문입니다?")
    r = build_briefing(policy_conn, me_conn, day=D2)
    assert titles(r, "urgent") == ["가제도"]
    assert titles(r, "changed") == ["나제도"] and titles(r, "new") == ["라제도"]
    assert titles(r, "uncertain") == ["다제도"] and titles(r, "ongoing") == []
    ch = section(r, "changed")[0]
    assert ch["change_summary"] == "공제율이 바뀌었다" and ch["stale"] is True
    assert ch["item_version"] == 2
    # changed + new + question; the urgent entry was urgent before and is 6 days away
    assert r["notify_count"] == 3 and r["body"]["open_questions"] == 1
    # same item, same version again -> ongoing
    r3 = build_briefing(policy_conn, me_conn, day=date(2026, 12, 5))
    assert set(titles(r3, "ongoing")) == {"나제도", "라제도"}
    assert r3["notify_count"] == 0  # the question was already there for the previous briefing


def test_urgent_notify_rules(policy_conn, me_conn, mk):
    mk("가제도", due="2026-12-19")
    mk("나제도", due="2026-12-05")
    build_briefing(policy_conn, me_conn, day=date(2026, 12, 4))
    # day 2026-12-05: 가제도 now within 14 days (new urgent -> notify); 나제도 due in 0 days (<=3 -> notify)
    r = build_briefing(policy_conn, me_conn, day=date(2026, 12, 5))
    assert titles(r, "urgent") == ["나제도", "가제도"] and r["notify_count"] == 2
    # next day: 가제도 was urgent and is 13 days away; 나제도 is past due and drops out of urgent
    r6 = build_briefing(policy_conn, me_conn, day=date(2026, 12, 6))
    assert titles(r6, "urgent") == ["가제도"] and r6["notify_count"] == 0


def test_states(policy_conn, me_conn, mk):
    done = mk("완료제도"); ign = mk("무시제도"); later = mk("나중제도"); past = mk("지난제도"); nosnooze = mk("무기한제도")
    benefit_repo.set_item_state(me_conn, done["id"], "done")
    benefit_repo.set_item_state(me_conn, ign["id"], "ignored")
    benefit_repo.set_item_state(me_conn, later["id"], "later", snooze_until="2026-12-10")
    benefit_repo.set_item_state(me_conn, past["id"], "later", snooze_until="2026-12-03")
    benefit_repo.set_item_state(me_conn, nosnooze["id"], "later")
    r = build_briefing(policy_conn, me_conn, day=D1)
    assert sorted(titles(r, "new")) == sorted(["지난제도", "무기한제도"])


def test_stale_entries(policy_conn, me_conn, mk, put_item, extracted):
    a = mk("가제도", deps={"housing_type": None})
    profile_repo.set_profile_values(me_conn, {"housing_type": "월세"})
    r = build_briefing(policy_conn, me_conn, day=D1)
    assert section(r, "new")[0]["stale"] is True
    no_match = put_item(extracted(title="아무 판정 없음"), url="https://x/z")
    r = build_briefing(policy_conn, me_conn, day=D1)
    assert titles(r, "new") == ["가제도"]


def test_passed_step_is_left_out_when_another_remains(policy_conn, me_conn, mk):
    # written after the first date had gone by, so the verdict still stands
    mk("가제도", judged="2026-12-02T00:00:00Z",
       todo=[step("2026-12-01", "지난 일"), step("2026-12-20", "남은 일"), step(None, "언제든 할 일")])
    e = section(build_briefing(policy_conn, me_conn, day=D1), "new")[0]
    assert [t["text"] for t in e["todo"]] == ["남은 일", "언제든 할 일"]
    assert e["due"] == "2026-12-20" and e["stale"] is False


def test_verdict_for_a_date_gone_by_waits_with_the_items_next_date(policy_conn, me_conn, mk):
    mk("원천세 신고", judged="2026-11-05T00:00:00Z", todo=[step("2026-11-10", "10월분 신고")],
       actions=[action("2026-11-10"), action("2026-12-10"), action("2027-01-11")])
    mk("끝난 일정", judged="2026-11-05T00:00:00Z", todo=[step("2026-11-10")],
       actions=[action("2026-11-10")])
    r = build_briefing(policy_conn, me_conn, day=D1)
    e = section(r, "urgent")[0]
    assert e["title"] == "원천세 신고" and e["stale"] is True and e["due"] == "2026-12-10"
    assert [t["text"] for t in e["todo"]] == ["10월분 신고"]  # all the verdict has
    gone = section(r, "new")[0]
    assert gone["title"] == "끝난 일정" and gone["stale"] is True and gone["due"] is None


def test_verdict_written_after_the_date_is_taken_at_its_word(policy_conn, me_conn, mk):
    # the item still has a date ahead (2026-12-31), but the verdict, written after 12-01, names none
    mk("가제도", judged="2026-12-02T00:00:00Z", todo=[step("2026-12-01")])
    e = section(build_briefing(policy_conn, me_conn, day=D1), "new")[0]
    assert e["due"] is None and e["stale"] is False and len(e["todo"]) == 1


def _set_item(policy_conn, item, **cols):
    """Change an item in place, without a new version (a new version would be judged again)."""
    import json

    if "body" in cols:
        cols["body_json"] = json.dumps(cols.pop("body"), ensure_ascii=False)
    sets = ", ".join(f"{k}=?" for k in cols)
    policy_conn.execute(f"UPDATE items SET {sets} WHERE id=?", (*cols.values(), item["id"]))
    policy_conn.commit()


def test_left_out_items_are_not_in_the_briefing_nor_counted(policy_conn, me_conn, mk):
    keep = mk("가제도")
    proposal = mk("정부안제도")
    unconfirmed = mk("미확정제도")
    ended = mk("기한지난제도")
    open_ended = mk("상시제도")
    _set_item(policy_conn, proposal, status="예고")
    _set_item(policy_conn, unconfirmed, confirmed=0)
    for item, text in ((ended, "2026. 3월"), (open_ended, "상시신청")):
        _set_item(policy_conn, item, body={**item["body"], "actions": [
            {"text": "신청", "due": None, "due_text": text, "documents": [], "quote": None}]})
    r = build_briefing(policy_conn, me_conn, day=D1)
    assert sorted(titles(r, "new")) == ["가제도", "상시제도"]
    assert r["entry_count"] == 2 and r["notify_count"] == 2
    assert r["body"]["left_out"] == 3
    assert keep["id"] in {e["item_id"] for e in section(r, "new")}


def test_entries_carry_flags_and_category(policy_conn, me_conn, mk):
    b = mk("나제도")
    r1 = build_briefing(policy_conn, me_conn, day=D1)
    e = section(r1, "new")[0]
    assert e["fresh"] is True and e["changed"] is False and e["category"] == "세금"
    me_conn.execute("UPDATE briefings SET created_at='2026-12-03T00:00:00Z'")
    me_conn.commit()
    policy_repo.update_item(
        policy_conn, b["id"], title=b["title"], aliases=[], summary="s", kind="rule", status="시행중",
        confirmed=True, effective_from=None, effective_to=None, tax_year=2026, basis_note=None,
        as_of="2026-12-01", body=b["body"], document_id=b["body"]["base"]["document_id"],
        section_id=None, change_summary="공제율이 바뀌었다")
    e2 = section(build_briefing(policy_conn, me_conn, day=D2), "changed")[0]
    assert e2["fresh"] is False and e2["changed"] is True and e2["change_summary"] == "공제율이 바뀌었다"
