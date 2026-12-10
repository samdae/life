"""An app as a project (life/tools/appkit/project.py): coming and late dates, progress, the weekly look,
what a finished project adds up to, and the words that find related benefits."""

from __future__ import annotations

from datetime import date, timedelta

from life.tools.appkit import project
from life.tools.appkit.spec import validate_spec

TODAY = date(2026, 12, 8)


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def wedding(**over) -> dict:
    spec = validate_spec({
        "name": "결혼 준비 스케줄", "icon": "💍", "description": "", "color": "pink",
        "collections": [
            {"key": "info", "label": "기본 정보", "single": True, "fields": [
                f("wedding_day", "결혼식 날", "date"), f("budget", "총예산", "money")]},
            {"key": "tasks", "label": "할 일", "single": False, "fields": [
                f("title", "할 일", "text", required=True), f("made", "적은 날", "date"),
                f("due", "언제까지", "date"), f("status", "상태", "choice", options=["예정", "미완료", "완료", "취소"]),
                f("cost", "비용", "money")]},
        ],
        "links": [], **over,
    })
    return {"id": 1, "spec": spec, "created_at": "2026-11-01T00:00:00Z"}


def rec(rid, values, collection="tasks", updated="2026-12-07T09:00:00Z"):
    return {"id": rid, "collection": collection, "values": values, "updated_at": updated}


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


def test_a_done_option_or_a_done_flag_marks_a_record_done():
    tasks = wedding()["spec"]["collections"][1]
    rule = project.done_rule(tasks)
    assert rule == {"key": "status", "values": ["완료", "취소"]}  # 미완료 is not done
    assert project.is_done(rule, {"status": "취소"}) and not project.is_done(rule, {"status": "미완료"})
    flag = {"key": "c", "label": "c", "single": False, "fields": [f("x", "할 일", "text"), f("ok", "완료했음", "bool")]}
    assert project.done_rule(flag) == {"key": "ok", "values": [True]}
    plain = {"key": "c", "label": "c", "single": False, "fields": [f("x", "메모", "text"), f("ok", "중요", "bool")]}
    assert project.done_rule(plain) is None


def test_the_due_day_is_the_date_field_that_reads_like_one():
    tasks = wedding()["spec"]["collections"][1]
    assert project.due_field(tasks) == "due"  # 언제까지, not 적은 날 that comes first
    only = {"key": "c", "label": "c", "single": False, "fields": [f("d", "날짜", "date")]}
    assert project.due_field(only) == "d"


def test_coming_late_next_and_reminders():
    app = wedding()
    records = [rec(1, {"title": "상견례", "due": day(3), "status": "예정"}),
               rec(2, {"title": "드레스 투어", "due": day(1), "status": "완료"}),  # done: never coming
               rec(3, {"title": "청첩장", "due": day(-2), "status": "예정"}),  # late
               rec(4, {"title": "본식", "due": day(40)}),
               rec(5, {"title": "날짜 없는 일", "status": "예정"}),
               rec(6, {"title": "오래 지난 일", "due": day(-45), "status": "예정"})]  # forgotten, not late
    coming = project.upcoming(app, records, TODAY)
    assert [(e["title"], e["days"]) for e in coming] == [("상견례", 3)]
    assert coming[0]["app_name"] == "결혼 준비 스케줄" and coming[0]["collection_label"] == "할 일"
    assert [e["title"] for e in project.overdue(app, records, TODAY)] == ["청첩장"]
    assert project.next_due(app, records, TODAY)["title"] == "상견례"
    assert [e["title"] for e in project.due_for_reminder(app, records, TODAY)] == ["상견례"]  # 3 days
    assert project.due_for_reminder(app, [rec(7, {"title": "x", "due": day(2)})], TODAY) == []  # not 0/1/3/7


def test_progress_and_the_week():
    app = wedding()
    records = [rec(1, {"title": "a", "status": "완료"}), rec(2, {"title": "b", "status": "예정", "due": day(2)}),
               rec(3, {"title": "c", "status": "완료"}, updated="2026-11-01T00:00:00Z"),
               rec(4, {"wedding_day": "2027-05-15"}, collection="info")]
    assert project.progress(app, records) == {"done": 2, "total": 3}
    assert project.week(app, records, TODAY) == {"done": 1, "coming": 1, "late": 0}
    no_rule = {"id": 2, "spec": validate_spec({"name": "메모", "collections": [
        {"key": "notes", "label": "메모", "single": False, "fields": [f("t", "글", "text")]}], "links": []})}
    assert project.progress(no_rule, [rec(1, {"t": "x"}, collection="notes")]) is None


def test_what_a_finished_project_adds_up_to():
    app = wedding()
    records = [rec(1, {"title": "스드메", "status": "완료", "cost": 3_000_000}),
               rec(2, {"title": "예식장", "status": "완료", "cost": 12_000_000}),
               rec(3, {"title": "신혼여행", "status": "취소"}),
               rec(4, {"budget": 30_000_000}, collection="info")]
    facts = dict(map(tuple, project.facts(app, records, TODAY)))
    assert facts["기간"] == "2026-11-01 ~ 2026-12-08 (38일)"
    assert facts["할 일"] == "3건 (완료 3건)"
    assert facts["할 일 · 비용 합계"] == "15,000,000원"
    assert facts["기본 정보 · 총예산"] == "30,000,000원"


def test_the_words_that_find_what_relates_to_an_app():
    plain = wedding()["spec"]
    assert project.terms(plain) == ["결혼"]  # 준비, 스케줄 say nothing
    tagged = wedding(keywords=["신혼부부", "혼인", "x", "신혼부부", "아주아주아주긴낱말입니다요"])["spec"]
    assert tagged["keywords"] == ["신혼부부", "혼인"]  # too short, repeated, too long: dropped
    assert project.terms(tagged) == ["신혼부부", "혼인", "결혼"]
    assert project.mentions(tagged, "결혼식 때 스드메 얼마 들었지?")
    assert not project.mentions(tagged, "가계부 보여줘")
    assert project.relates(tagged, "신혼부부 전세자금 대출", [], "")
    assert project.relates(tagged, "주거 지원", ["혼인 가구 지원"], None)
    assert not project.relates(tagged, "월세액 세액공제", [], "월세를 내는 근로자")
