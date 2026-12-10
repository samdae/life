"""App specs, record values, the basic screen and profile links (life/tools/appkit: spec, values, views)."""

from __future__ import annotations

import copy
from datetime import date

import pytest

from life.core import config
from life.tools.appkit import spec as app_spec
from life.tools.appkit import values as app_values
from life.tools.appkit import views as app_views
from life.tools.appkit.spec import SpecError, clean_record, clean_seed, upgrade_spec, validate_spec

TODAY = date(2026, 12, 8)


def field(key, label, type_, *, options=(), required=False, unit=""):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": unit}


def wedding() -> dict:
    return {
        "name": "결혼 준비", "icon": "💍", "description": "일정과 예산", "color": "pink",
        "collections": [
            {"key": "info", "label": "기본 정보", "single": True, "fields": [
                field("wedding_day", "결혼식 날", "date"), field("budget", "총예산", "money")]},
            {"key": "tasks", "label": "할 일", "single": False, "fields": [
                field("title", "할 일", "text", required=True), field("due", "언제까지", "date"),
                field("time", "시각", "time"),
                field("status", "상태", "choice", options=["예정", "진행 중", "완료"])]},
            {"key": "spend", "label": "지출", "single": False, "fields": [
                field("day", "날짜", "date", required=True), field("amount", "금액", "money", required=True),
                field("kind", "분류", "choice", options=["예식장", "병원비", "기타"]),
                field("memo", "메모", "text")]},
        ],
        "links": [{"collection": "spend", "profile_field": "medical_expenses", "field": "amount",
                   "where_field": "kind", "where_value": "병원비"}],
    }


def test_a_good_spec_is_cleaned():
    s = validate_spec(wedding())
    assert s["name"] == "결혼 준비" and s["icon"] == "💍" and s["color"] == "pink"
    assert [c["key"] for c in s["collections"]] == ["info", "tasks", "spend"]
    assert s["collections"][2]["fields"][1]["unit"] == "원"  # money gets 원 when no unit is given
    assert s["links"][0] == {"collection": "spend", "profile_field": "medical_expenses", "field": "amount",
                             "where_field": "kind", "where_value": "병원비"}
    lines = app_spec.describe(s)
    assert lines[0] == "기본 정보 (한 건): 결혼식 날(날짜), 총예산(금액)"
    assert "상태(고르기: 예정/진행 중/완료)" in lines[1] and "할 일(글, 필수)" in lines[1]
    assert lines[-1] == "프로필 연결: 올해 지출 중 분류 '병원비'인 금액 합계 → 올해 의료비 본인 부담액"


def test_unknown_colour_and_bad_icon_fall_back():
    raw = wedding()
    raw["icon"] = "너무 긴 아이콘"
    raw["color"] = "neon"
    s = validate_spec(raw)
    assert s["icon"] == app_spec.DEFAULT_ICON and s["color"] == app_spec.DEFAULT_COLOR


def broken(path, value):
    raw = wedding()
    target = raw
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return raw


@pytest.mark.parametrize("raw, words", [
    (broken(["name"], ""), "앱 이름"),
    (broken(["collections"], []), "기록 묶음은"),
    (broken(["collections", 1, "key"], "info"), "두 번"),
    (broken(["collections", 1, "key"], "Tasks"), "영문 소문자"),
    (broken(["collections", 1, "fields"], []), "칸은"),
    (broken(["collections", 1, "fields", 0, "key"], "Title"), "영문 소문자"),
    (broken(["collections", 1, "fields", 1, "key"], "title"), "두 번"),
    (broken(["collections", 1, "fields", 0, "type"], "script"), "쓸 수 없어요"),
    (broken(["collections", 1, "fields", 3, "options"], []), "선택지가"),
    (broken(["links", 0, "collection"], "info"), "한 건짜리"),
    (broken(["links", 0, "collection"], "nope"), "없거나"),
    (broken(["links", 0, "field"], "memo"), "숫자나 금액"),
    (broken(["links", 0, "profile_field"], "birth_year"), "금액 칸만"),
    (broken(["links", 0, "where_value"], None), "반쪽"),
    (broken(["links", 0, "where_value"], "여행"), "선택지여야"),
])
def test_broken_specs_say_what_is_wrong(raw, words):
    with pytest.raises(SpecError, match=words):
        validate_spec(raw)


def test_records_are_checked_against_their_collection():
    s = validate_spec(wedding())
    assert clean_record(s, "spend", {"day": "2026-12-01", "amount": "12,000", "kind": "기타", "memo": " ",
                                     "other": "x"}) == {"day": "2026-12-01", "amount": 12000, "kind": "기타"}
    assert clean_record(s, "tasks", {"title": "촬영", "time": "9:05"}) == {"title": "촬영", "time": "09:05"}
    with pytest.raises(SpecError, match="14:30처럼"):
        clean_record(s, "tasks", {"title": "촬영", "time": "25:00"})
    with pytest.raises(SpecError, match="금액"):
        clean_record(s, "spend", {"day": "2026-12-01"})
    assert clean_record(s, "spend", {"kind": "기타"}, partial=True) == {"kind": "기타"}  # a change to merge
    with pytest.raises(SpecError, match="골라"):
        clean_record(s, "spend", {"day": "2026-12-01", "amount": 1, "kind": "여행"})
    with pytest.raises(SpecError, match="없는 날"):
        clean_record(s, "spend", {"day": "2026-02-30", "amount": 1})
    with pytest.raises(SpecError, match="0 이상"):
        clean_record(s, "spend", {"day": "2026-12-01", "amount": -5})
    with pytest.raises(SpecError, match="'gifts' 기록 묶음이 없어요"):
        clean_record(s, "gifts", {"title": "x"})
    assert app_spec.display(s["collections"][2]["fields"][1], 1234567) == "1,234,567원"


def test_one_value_is_cleaned_and_shown_by_its_field_type():
    assert app_values.clean(field("n", "키", "number", unit="cm"), "1,234.50") == 1234.5
    assert app_values.clean(field("n", "키", "number"), "170") == 170
    assert app_values.clean(field("ok", "했나", "bool"), "예") is True
    assert app_values.clean(field("ok", "했나", "bool"), 0) is False
    assert app_values.clean(field("memo", "메모", "text"), 12) == "12"
    with pytest.raises(SpecError, match="200자 이내"):
        app_values.clean(field("memo", "메모", "text"), "가" * (app_values.TEXT_CHARS + 1))
    assert len(app_values.clean(field("memo", "메모", "longtext"), "가" * app_values.LONGTEXT_CHARS)) == 4000
    with pytest.raises(SpecError, match="숫자를"):
        app_values.clean(field("n", "키", "number"), True)
    assert app_values.display(field("n", "키", "number", unit="cm"), 170.25) == "170.25cm"
    assert app_values.display(field("ok", "했나", "bool"), False) == "아니오"
    assert app_values.display(field("memo", "메모", "text"), None) == ""


def test_the_field_types_keep_their_names_under_the_spec():
    """Other domains say spec.SpecError, spec.display, ...: the same things as in values."""
    assert app_spec.SpecError is app_values.SpecError and app_spec.display is app_values.display
    assert app_spec.FIELD_TYPES is app_values.FIELD_TYPES and app_spec.TYPE_LABELS is app_values.TYPE_LABELS
    assert (app_spec.TEXT_CHARS, app_spec.LONGTEXT_CHARS) == (app_values.TEXT_CHARS, app_values.LONGTEXT_CHARS)
    assert set(app_values.TYPE_LABELS) == set(app_values.FIELD_TYPES)


def test_seed_keeps_what_fits_and_one_record_per_single_collection():
    s = validate_spec(wedding())
    seed = clean_seed(s, [
        {"collection": "tasks", "values_json": '{"title": "상견례", "status": "예정"}'},
        {"collection": "tasks", "values_json": '{"status": "예정"}'},  # no title: dropped
        {"collection": "tasks", "values_json": "not json"},
        {"collection": "nope", "values_json": '{"title": "x"}'},
        {"collection": "info", "values_json": '{"wedding_day": "2027-05-15"}'},
        {"collection": "info", "values_json": '{"budget": 1}'},  # a second single record: dropped
        {"collection": "tasks", "values": {"title": "청첩장"}},
    ])
    assert seed == [{"collection": "tasks", "values": {"title": "상견례", "status": "예정"}},
                    {"collection": "info", "values": {"wedding_day": "2027-05-15"}},
                    {"collection": "tasks", "values": {"title": "청첩장"}}]
    many = [{"collection": "tasks", "values": {"title": f"할 일 {i}"}} for i in range(100)]
    assert len(clean_seed(s, many)) == app_spec.MAX_SEED


def old_ledger() -> dict:
    """A spec as stored before collections: one fields list and views."""
    return {
        "name": "가계부", "icon": "💰", "description": "쓴 돈 적기",
        "fields": [field("day", "날짜", "date", required=True), field("amount", "금액", "money", required=True),
                   field("category", "분류", "choice", options=["식비", "병원비"])],
        "views": [{"type": "list", "title": "기록", "field": "day", "op": None, "period": None, "group_by": None}],
        "links": [{"profile_field": "medical_expenses", "field": "amount", "where_field": "category",
                   "where_value": "병원비"}],
    }


def test_an_old_spec_becomes_one_main_collection():
    up = upgrade_spec(old_ledger())
    assert up["collections"] == [{"key": "main", "label": "기록", "single": False, "fields": old_ledger()["fields"]}]
    assert up["links"][0]["collection"] == "main" and "views" not in up and up["color"] == "green"
    s = validate_spec(old_ledger())  # an old spec still passes as a whole
    assert s["collections"][0]["key"] == "main"
    assert upgrade_spec(s) is s  # a current spec is left alone


def rec(id_, collection="spend", created="2026-12-01T00:00:00Z", **values):
    return {"id": id_, "collection": collection, "values": values, "created_at": created}


def test_the_basic_screen_lists_each_collection_by_its_date():
    s = validate_spec(wedding())
    records = [rec(5, "tasks", title="촬영"),
               rec(4, day="2026-12-05", amount=30000, kind="병원비"),
               rec(3, day="2026-12-07", amount=8000),
               rec(2, day="2026-11-30", amount=50000, kind="병원비"),
               rec(1, "info", wedding_day="2027-05-15")]
    sections = app_views.basic_sections(s, records)
    assert [x["key"] for x in sections] == ["info", "tasks", "spend"]
    assert sections[0]["single"] and sections[0]["rows"][0]["cells"] == [["결혼식 날", "2027-05-15"]]
    assert [r["id"] for r in sections[2]["rows"]] == [3, 4, 2]  # by the date field, newest first
    assert sections[2]["rows"][0]["cells"][1] == ["금액", "8,000원"]


def test_each_section_of_the_basic_screen_has_its_form():
    s = validate_spec(wedding())
    spent = rec(4, day="2026-12-05", amount=30000, kind="병원비")
    records = [rec(5, "tasks", title="촬영"), spent, rec(1, "info", wedding_day="2027-05-15", budget=50000000)]

    def texts(section):
        return {f["key"]: f["text"] for f in section["form"]}

    info, tasks, spend = app_views.form_sections(s, records)
    assert texts(info) == {"wedding_day": "2027-05-15", "budget": "50,000,000"}  # the one record, to change
    today = config.today_local().isoformat()
    assert texts(tasks) == {"title": "", "due": today, "time": "", "status": ""}  # a new record: today filled in
    assert texts(spend) == {"day": today, "amount": "", "kind": "", "memo": ""}
    assert "editing" not in spend and spend["fed_by"] == ""
    assert [f["options"] for f in tasks["form"] if f["key"] == "status"] == [["예정", "진행 중", "완료"]]

    info, tasks, spend = app_views.form_sections(s, records, spent)  # one record being edited
    assert spend["editing"] is spent and "editing" not in tasks
    assert texts(spend) == {"day": "2026-12-05", "amount": "30,000", "kind": "병원비", "memo": ""}
    assert texts(tasks)["due"] == today

    s["collections"][2]["fed_by"] = "check"  # a collection the app's code fills
    assert app_views.form_sections(s, records)[2]["fed_by"] == "check"
    assert app_views.record_form(s["collections"][1], {"title": "x"}, fill_today=False)[1]["value"] is None


def test_link_suggestions_sum_this_year_of_their_collection():
    s = validate_spec(wedding())
    records = [rec(1, day="2026-03-02", amount=30000, kind="병원비"),
               rec(2, day="2026-12-05", amount=20000, kind="병원비"),
               rec(3, day="2025-12-30", amount=99000, kind="병원비"),
               rec(4, day="2026-12-05", amount=7000, kind="기타"),
               rec(5, "tasks", title="병원비 아닌 것")]
    out = app_views.link_suggestions(s, records, {}, today=TODAY)
    assert out == [{"index": 0, "profile_field": "medical_expenses", "label": "올해 의료비 본인 부담액",
                    "what": "올해 '병원비' 금액 합계", "total": 50000, "total_text": "50,000원",
                    "current": None}]
    assert app_views.link_suggestions(s, records, {"medical_expenses": 50000}, today=TODAY) == []
    assert app_views.link_suggestions(s, records, {"medical_expenses": 10000}, today=TODAY)[0]["current"] == "10,000원"


def test_a_record_without_a_date_uses_the_day_it_was_made():
    s = validate_spec(wedding())
    tasks = copy.deepcopy(s["collections"][1])
    tasks["fields"] = [f for f in tasks["fields"] if f["type"] != "date"]
    assert app_views.record_day(tasks, rec(1, "tasks", created="2026-11-30T16:00:00Z", title="x")) == "2026-12-01"
