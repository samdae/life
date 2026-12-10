import copy
from datetime import date

from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget
from life.apps.benefits.pipeline.lifecycle import ENDED_REASON, refresh_item_statuses, upcoming_dues
from life.apps.benefits.pipeline.upsert import upsert_extracted


def action(due):
    return {"text": "납부", "due": due, "due_text": None, "documents": [], "quote": None}


def test_upcoming_dues_reads_the_base_and_the_amendments():
    body = {"actions": [action("2026-01-12"), action("2026-02-10"), action(None)],
            "amendments": [{"actions": [action("2026-03-10"), action("2026-02-10")]}, {}]}
    assert upcoming_dues(body, "2026-02-10") == ["2026-02-10", "2026-03-10"]
    assert upcoming_dues(body, "2026-03-11") == []
    assert upcoming_dues({}, "2026-01-01") == []


def test_one_off_deadline_ends_the_day_after_its_last_day(policy_conn, put_item, extracted):
    item = put_item(extracted(title="종합부동산세 납부", kind="deadline", actions=[action("2026-12-15")]))
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 15)) == {"started": 0, "ended": 0}
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 16)) == {"started": 0, "ended": 1}
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert cur["status"] == "종료" and cur["ended_at"] == "2026-12-16"
    assert cur["ended_reason"] == ENDED_REASON
    assert cur["current_version"] == 1
    # ended items are not looked at again
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 17)) == {"started": 0, "ended": 0}


def test_rules_open_ended_steps_and_last_years_dates_are_left_alone(policy_conn, put_item, extracted):
    put_item(extracted(title="월세 세액공제", kind="rule", effective_to="2025-12-31",
                       actions=[action("2026-01-31")]))
    put_item(extracted(title="간소화 자료 내려받기", kind="procedure",
                       actions=[action("2026-01-31"), action(None)]), url="https://x/b")
    put_item(extracted(title="공제 증빙 서류 내기", kind="procedure", actions=[action("2026-02-28")]),
             url="https://x/c", meta={"basis": "previous_year", "tax_year": 2025})
    put_item(extracted(title="날짜 없는 일정", kind="deadline", actions=[]), url="https://x/d")
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 3)) == {"started": 0, "ended": 0}
    assert len(policy_repo.list_items(policy_conn)) == 4


def test_period_end_closes_a_one_off_without_steps(policy_conn, put_item, extracted):
    put_item(extracted(title="기한 후 신청 기간", kind="deadline", actions=[], effective_to="2026-12-01"))
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 1))["ended"] == 0
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 2))["ended"] == 1


def test_later_date_in_an_amendment_keeps_the_item_open(policy_conn, put_item, mk_doc, extracted):
    item = put_item(extracted(title="부가가치세 납부", kind="deadline", actions=[action("2026-10-26")]))
    doc, sec, text = mk_doc(url="https://o/extended", source_key="press", kind="board",
                            published_at="2026-10-05")
    later = extracted(title="부가가치세 납부", kind="deadline", actions=[action("2026-12-28")])
    resolve = {"resolve": {"decisions": [{"new_index": 0, "relation": "update",
                                          "match_key": item["key"], "change_summary": "기한 연장"}]}}
    upsert_extracted(policy_conn, FakeProvider(resolve), [copy.deepcopy(later)], document=doc,
                     section=sec, section_text=text, domain="tax", budget=Budget(5))
    assert policy_repo.get_item(policy_conn, item["id"])["body"]["amendments"]
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 3))["ended"] == 0
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 29))["ended"] == 1


def test_confirmed_item_starts_on_its_start_date(policy_conn, put_item, extracted):
    item = put_item(extracted(title="보육수당 비과세 확대", kind="change", status="시행예정",
                              effective_from="2027-01-01"))
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 31)) == {"started": 0, "ended": 0}
    assert refresh_item_statuses(policy_conn, today=date(2027, 1, 1)) == {"started": 1, "ended": 0}
    cur = policy_repo.get_item(policy_conn, item["id"])
    assert cur["status"] == "시행중" and cur["current_version"] == 2
    assert cur["body"] == item["body"] and cur["title"] == item["title"]
    summary = policy_repo.list_versions(policy_conn, item["id"])[0]["change_summary"]
    assert "시행일(2027-01-01)" in summary
    # the new version has its evidence, so the judge still gets the source text
    assert policy_repo.list_evidence(policy_conn, item["id"])
    assert refresh_item_statuses(policy_conn, today=date(2027, 1, 2)) == {"started": 0, "ended": 0}


def test_unconfirmed_item_does_not_start_by_itself(policy_conn, put_item, extracted):
    item = put_item(extracted(title="확정 전 개편안", status="시행예정", confirmed=False,
                              effective_from="2026-01-01"))
    assert refresh_item_statuses(policy_conn, today=date(2026, 12, 3)) == {"started": 0, "ended": 0}
    assert policy_repo.get_item(policy_conn, item["id"])["status"] == "시행예정"
