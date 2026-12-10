import pytest

from life.apps.benefits.pipeline import arrange


def gov24(field=None, due_text=None, **kw):
    actions = [{"text": "신청", "due": None, "due_text": due_text}] if due_text is not None else []
    return {"domain": "benefit", "status": "시행중", "confirmed": True,
            "body": {"actions": actions, "catalog": {"field": field}}, **kw}


# --- categories -------------------------------------------------------------------------------


def test_category_by_domain_then_service_field():
    assert arrange.category_of({"domain": "tax", "body": {}}) == "세금"
    assert arrange.category_of({"domain": "business", "body": {}}) == "사업자"
    assert arrange.category_of(gov24("보건·의료")) == "보건·의료"
    assert arrange.category_of(gov24(None)) == "기타"
    assert arrange.category_of(gov24("  ")) == "기타"
    assert arrange.category_of(None) == "기타"


def test_groups_biggest_first_ties_in_fixed_order_rows_keep_order():
    rows = [("a", "보건·의료"), ("b", "세금"), ("c", "보건·의료"), ("d", "생활안정"), ("e", "새분야"),
            ("f", "새분야")]
    groups = arrange.group_by_category(rows, lambda r: r[1])
    assert [g["name"] for g in groups] == ["보건·의료", "새분야", "세금", "생활안정"]
    assert [r[0] for r in groups[0]["rows"]] == ["a", "c"]


# --- tiers ------------------------------------------------------------------------------------


@pytest.mark.parametrize("verdict, grade, tier", [
    ("해당", 1, "mine"), ("해당", None, "mine"), ("해당", 2, "worth"), ("해당", 3, "reference"),
    ("불확실", 1, "maybe"), ("불확실", 2, "maybe"), ("불확실", None, "maybe"), ("불확실", 3, "reference"),
])
def test_tier_of(verdict, grade, tier):
    assert arrange.tier_of(verdict, grade) == tier


def test_tiers_are_in_reading_order_and_only_reference_folds():
    assert arrange.TIER_IDS == ("mine", "maybe", "worth", "reference")
    assert [t["folded"] for t in arrange.TIERS] == [False, False, False, True]


# --- left out ---------------------------------------------------------------------------------


@pytest.mark.parametrize("text, end", [
    ("2026.01.01~2026.12.31", "2026-12-31"),
    ("2026. 3월", "2026-03-31"),
    ("2026년 3월 31일까지", "2026-03-31"),
    ("2026-02-01 ~ 2026-02-28 신청 마감", "2026-02-28"),
    ("2026.03", "2026-03-31"),
    ("2024.2.29", "2024-02-29"),
])
def test_period_end_reads_periods_with_their_year(text, end):
    assert arrange.period_end(text) == end


@pytest.mark.parametrize("text", [
    None, "", "상시신청", "접수기관 별 상이", "사업공고에 따름", "11월", "매년 초", "다음해 5월",
    "2026.01.01~", "2026.1.1부터", "2026년 상반기",
    "생식세포 채취일로부터 6개월 (2025.1.1. 을 포함하여 그 이후에 생식세포를 채취한 자일 것)",
    "2026.13.01", "2026.02.30", "2026. 3. 2.(월) ~ 3. 31.(화)",
])
def test_period_end_leaves_everything_else_alone(text):
    assert arrange.period_end(text) is None


def test_period_ended_needs_every_step_over():
    day = "2026-12-08"
    assert arrange.period_ended(gov24(due_text="2026. 3월"), day) is True
    assert arrange.period_ended(gov24(due_text="2026.01.01~2026.12.31"), day) is False
    assert arrange.period_ended(gov24(due_text="2026.01.01~2026.12.31"), "2027-01-01") is True
    assert arrange.period_ended(gov24(due_text="상시신청"), day) is False
    assert arrange.period_ended(gov24(), day) is False
    item = gov24(due_text="2026. 3월")
    item["body"]["actions"].append({"text": "또 신청", "due": None, "due_text": "사업공고에 따름"})
    assert arrange.period_ended(item, day) is False
    # dated steps are lifecycle.py's business, not ours
    dated = {"domain": "tax", "status": "시행중", "confirmed": True,
             "body": {"actions": [{"text": "신고", "due": "2026-05-31", "due_text": "2026. 5월"}]}}
    assert arrange.period_ended(dated, day) is False


def test_unsettled_and_left_out_reason():
    assert arrange.unsettled(gov24(status="예고")) is True
    assert arrange.unsettled(gov24(confirmed=False)) is True
    assert arrange.unsettled(gov24(confirmed=0)) is True
    assert arrange.unsettled(gov24(status="시행예정")) is False
    assert arrange.left_out_reason(gov24(), "2026-12-08") is None
    assert arrange.left_out_reason(gov24(status="예고"), "2026-12-08") == arrange.UNSETTLED
    both = gov24(due_text="2026. 3월", status="예고")
    assert arrange.left_out_reason(both, "2026-12-08") == arrange.PERIOD_ENDED
    assert arrange.left_out_reason(None, "2026-12-08") is None


# --- the first button -------------------------------------------------------------------------


@pytest.mark.parametrize("tags, state, label, again", [
    (None, "done", "신청함", False),
    ({"kind": "support", "pattern": "once"}, "done", "신청함", False),
    ({"kind": "program", "pattern": "once"}, "done", "신청함", False),
    ({"kind": "support", "pattern": "repeat"}, "using", "쓰는 중", False),
    ({"kind": "support", "pattern": "ongoing"}, "using", "받는 중", False),
    ({"kind": "support", "pattern": "yearly"}, "done", "올해 함", True),
    ({"kind": "other", "pattern": "once"}, "done", "확인함", False),
    ({"kind": "other", "pattern": "yearly"}, "done", "확인함", True),
    ({"kind": "duty", "pattern": "once"}, "done", "했어요", False),
    ({"kind": "duty", "pattern": "yearly"}, "done", "올해 함", True),
    ({"kind": "duty", "pattern": "ongoing"}, "done", "하고 있어요", False),
    ({"kind": "duty", "pattern": "repeat"}, "done", "했어요", False),
])
def test_use_action(tags, state, label, again):
    a = arrange.use_action(tags)
    assert (a["state"], a["label"], a["again"]) == (state, label, again)


def test_use_action_notes():
    assert arrange.use_action({"kind": "other", "pattern": "once"})["note"] == "확인했다고 표시했어요."
    assert "내년" in arrange.use_action({"kind": "other", "pattern": "yearly"})["note"]
    assert arrange.use_action(None)["note"] == "신청했다고 표시했어요."
    assert arrange.use_action({"kind": "support", "pattern": "yearly"})["note"] is None  # the yearly note
