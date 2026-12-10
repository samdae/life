"""What the registry gathers from the apps besides their reports (tests/core/test_report.py): the
screens the chat can open, what a question can be about, an app's frame around one of the assistant's
pages, and the sources for a question."""

from __future__ import annotations

import pytest

from life.core import registry
from life.core.registry import App, Page
from life.core.report import Source


@pytest.fixture
def scratch_registry(monkeypatch):
    monkeypatch.setattr(registry, "_apps", {})


def app(key: str, order: int, **offers) -> App:
    return registry.register(App(key=key, name=key, icon="·", color="gray", url=f"/{key}", order=order, **offers))


def test_pages_come_in_the_apps_order_and_a_taken_name_is_left_out(scratch_registry):
    app("late", 20, pages=[Page("news", "/late/news", "소식"), Page("wallet", "/late/wallet", "늦은 지갑")])
    app("early", 10, pages=[Page("wallet", "/wallet", "내 혜택", "쓰는 중인 혜택")])
    app("quiet", 5)
    assert [(p.key, p.url) for p in registry.pages()] == [("wallet", "/wallet"), ("news", "/late/news")]
    assert registry.pages()[0].hint == "쓰는 중인 혜택" and registry.pages()[1].hint == ""


def test_subjects_are_what_each_app_knows_of_the_ids(scratch_registry):
    asked: list = []

    def knows(*mine):
        def subjects(ctx, ids):
            asked.append(list(ids))
            return {i: {"title": f"항목 {i}", "url": f"/items/{i}"} for i in ids if i in mine}
        return subjects

    def broken(ctx, ids):
        raise RuntimeError("no titles today")

    app("first", 10, subjects=knows(1, 2))
    app("broken", 15, subjects=broken)
    app("second", 20, subjects=knows(2, 3))
    got = registry.subjects(None, [3, None, 1, 3, 9])
    assert asked == [[3, 1, 9], [3, 1, 9]]  # each id once, nothing for None
    assert got == {1: {"title": "항목 1", "url": "/items/1", "app": "first"},
                   3: {"title": "항목 3", "url": "/items/3", "app": "second"}}
    assert registry.subjects(None, [2])[2]["app"] == "first"  # the first app that knows it
    asked.clear()
    assert registry.subjects(None, [None]) == {} and asked == []


def test_a_page_stands_in_the_frame_of_the_first_app_that_hosts_it(scratch_registry):
    def hosts(page, template):
        return lambda name, request, me: {"template": template, "who": me} if name == page else None

    def broken(name, request, me):
        raise RuntimeError("no frame today")

    app("broken", 5, frame=broken)
    app("first", 10, frame=hosts("ask", "first.html"))
    app("second", 20, frame=hosts("ask", "second.html"))
    app("plain", 30)
    assert registry.frame("ask", None, "me") == {"template": "first.html", "who": "me"}
    assert registry.frame("chat", None, "me") is None


def test_the_sources_for_a_question_come_from_every_app_that_has_some(scratch_registry):
    seen: list = []

    def knows(key):
        def context(ctx, question, subject):
            seen.append((key, question, subject))
            return {"focus": None, "sources": [Source(key=key, row={"key": key}, text="글")]}
        return context

    app("late", 20, answer_context=knows("late"))
    app("early", 10, answer_context=knows("early"))
    app("nothing", 15, answer_context=lambda ctx, question, subject: None)
    app("silent", 5)
    got = registry.answer_contexts(None, "월세?", {"item_id": 4})
    assert [g["app"] for g in got] == ["early", "late"] and got[0]["sources"][0].key == "early"
    assert seen == [("early", "월세?", {"item_id": 4}), ("late", "월세?", {"item_id": 4})]


def test_an_app_that_fails_to_hand_over_its_sources_fails_the_answer(scratch_registry):
    def broken(ctx, question, subject):
        raise RuntimeError("no documents today")

    app("broken", 10, answer_context=broken)
    with pytest.raises(RuntimeError):
        registry.answer_contexts(None, "월세?")
