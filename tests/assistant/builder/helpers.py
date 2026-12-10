"""What the builder's tests (and the chat's, when a turn builds) share: two app specs, a screen that
passes the rules, and a design as the build model writes it."""

from __future__ import annotations


def ledger_spec() -> dict:
    return {
        "name": "가계부", "icon": "💰", "description": "",
        "fields": [
            {"key": "day", "label": "날짜", "type": "date", "options": [], "required": True, "unit": ""},
            {"key": "amount", "label": "금액", "type": "money", "options": [], "required": True, "unit": ""},
            {"key": "category", "label": "분류", "type": "choice", "options": ["식비", "병원비"],
             "required": False, "unit": ""},
        ],
        "views": [{"type": "list", "title": "기록", "field": "day", "op": None, "period": None,
                   "group_by": None}],
        "links": [],
    }


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def wedding_spec() -> dict:
    return {
        "name": "결혼 준비", "icon": "💍", "description": "", "color": "pink",
        "collections": [
            {"key": "info", "label": "기본 정보", "single": True, "fields": [
                f("wedding_day", "결혼식 날", "date"), f("place", "장소", "text")]},
            {"key": "tasks", "label": "할 일", "single": False, "fields": [
                f("title", "할 일", "text", required=True), f("due", "언제까지", "date"),
                f("status", "상태", "choice", options=["예정", "완료"])]},
        ],
        "links": [],
    }


SCREEN = '<main id="a"></main><script>life.list("tasks").then(r => { a.textContent = r.length; });</script>'


def for_model(spec):
    """A spec as the build model writes it (every key its schema asks for)."""
    if not isinstance(spec, dict) or "collections" not in spec:
        return spec
    return {"actions": [], "jobs": [], "accounts": [], **spec,
            "collections": [{"fed_by": "", **c} for c in spec["collections"]]}


def plan(**over) -> dict:
    data = {"reply": "결혼 준비 앱을 만들었어요.", "questions": [], "spec": {**wedding_spec(), "keywords": ["신혼부부", "결혼"]},
            "features": ["할 일 체크", "D-day"], "code_brief": "",
            "seed": [{"collection": "tasks", "values_json": '{"title": "상견례", "status": "예정"}'},
                     {"collection": "tasks", "values_json": '{"status": "예정"}'},  # no title: dropped
                     {"collection": "info", "values_json": '{"wedding_day": "2027-05-15"}'}],
            "screen_brief": "첫 화면에 D-day와 이번 주 할 일.", "shared": False}
    data.update(over)
    data["spec"] = for_model(data["spec"])
    return data
