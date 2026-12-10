"""물어보기 (life.assistant.chat.ask): a question waits, the worker answers it from what the apps hand
over (registry.answer_contexts) and checks every quote. What 정부 혜택 hands over is tested in
tests/apps/benefits/test_ask.py."""

import time

import pytest

from life.apps.benefits.repo import member as benefit_repo
from life.assistant.chat import ask
from life.assistant.chat import repo as chat_repo
from life.core import registry
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError
from life.core.profile import repo as profile_repo
from life.core.report import Source

QUOTE = "월세액의 15%를 세액공제"


def answer(**over):
    r = {"answer": "공제됩니다.", "citations": [{"file": "sources/1.txt", "quote": QUOTE}],
         "uncertain": False, "missing": [{"field": None, "question": "월세는?"}], "followups": ["더?"]}
    r.update(over)
    return {"ask": r}


def test_submit_only_queues(me_conn):
    aid = ask.submit_question("질문?", item_id=None)
    row = chat_repo.get_ask(me_conn, aid)
    assert row["status"] == "queued" and row["question"] == "질문?"


def test_process_next_empty(life_home):
    assert ask.process_next(FakeProvider()) is False


def test_process_next_answer_and_citations(policy_conn, me_conn, put_item, extracted):
    item = put_item(extracted(), title="월세 안내 문서")
    other = put_item(extracted(title="아동수당 지급 제도"), url="https://x/b")
    benefit_repo.save_match(me_conn, item_id=item["id"], item_version=1, profile_hash="h", verdict="해당",
                       stage="llm", why="이유", headline="신청")
    profile_repo.set_profile_values(me_conn, {"total_salary": 1})
    aid = ask.submit_question("월세 세액공제 되나요", item_id=item["id"])
    fp = FakeProvider(answer(citations=[
        {"file": "sources/1.txt", "quote": QUOTE},
        {"file": "sources/1.txt", "quote": "원문에 없는 문장입니다"},
        {"file": "sources/99.txt", "quote": QUOTE}]))
    assert ask.process_next(fp) is True
    row = chat_repo.get_ask(me_conn, aid)
    assert row["status"] == "done"
    a = row["answer"]
    assert [c["verified"] for c in a["citations"]] == [True, False, False]
    assert a["citations"][0]["doc_title"] == "월세 안내 문서" and a["citations"][0]["doc_url"] == "https://x/a"
    assert a["citations"][2]["doc_title"] is None
    assert set(a) == {"answer", "citations", "uncertain", "missing", "followups"}
    call = fp.calls[0]
    assert call["tier"] == "smart" and "items.json" in call["files"] and "sources/1.txt" in call["files"]
    assert f"- {item['key']}: sources/1.txt" in call["prompt"]
    assert "월세 세액공제 되나요" in call["prompt"] and "total_salary" in call["prompt"]
    import json
    rows = json.loads(call["files"]["items.json"])
    assert rows[0]["key"] == item["key"] and rows[0]["my_verdict"]["verdict"] == "해당"
    assert rows[1]["my_verdict"] is None if len(rows) > 1 else True
    assert call["prompt"].count(item["title"]) >= 1


def test_process_next_no_items(life_home, me_conn):
    ask.submit_question("아무 관련 없는 질문 xyz")
    fp = FakeProvider(answer(citations=[]))
    ask.process_next(fp)
    assert "없음" in fp.calls[0]["prompt"]
    assert list(fp.calls[0]["files"]) == ["items.json"]


def test_the_sources_of_every_app_are_numbered_together_and_a_quote_is_checked_in_its_own(life_home, me_conn,
                                                                                             monkeypatch):
    """The chat does not know which app a source is from: any app that offers answer_context is read."""
    asked: list = []

    def knows(key, text, focus=None, doc=None):
        def context(ctx, question, subject):
            asked.append((key, question, subject))
            return {"focus": focus, "sources": [Source(key=key, row={"key": key, "title": f"{key} 문서"}, text=text[:6],
                                                       full=text, doc_of=doc)]}
        return context

    monkeypatch.setattr(registry, "_apps", {})
    registry.register(registry.App(key="second", name="둘째", icon="·", color="gray", url="/second", order=20,
                                   answer_context=knows("ledger", "지난달 병원비는 15,000원이었다")))
    registry.register(registry.App(key="first", name="첫째", icon="·", color="gray", url="/first", order=10,
                                   answer_context=knows("rent", "월세액의 15%를 세액공제한다", focus="월세 세액공제",
                                                        doc=lambda quote: ("월세 안내", "https://x/a"))))
    aid = ask.submit_question("병원비 얼마였지", item_id=7)
    fp = FakeProvider(answer(citations=[{"file": "sources/1.txt", "quote": "15%를 세액공제"},
                                        {"file": "sources/2.txt", "quote": "병원비는 15,000원"},
                                        {"file": "sources/2.txt", "quote": "15%를 세액공제"}]))
    assert ask.process_next(fp) is True
    assert asked == [("rent", "병원비 얼마였지", {"item_id": 7}), ("ledger", "병원비 얼마였지", {"item_id": 7})]
    call = fp.calls[0]
    assert list(call["files"]) == ["items.json", "sources/1.txt", "sources/2.txt"]
    assert call["files"]["sources/1.txt"] == "월세액의 1"  # the model reads `text`, the cut one
    assert "- rent: sources/1.txt\n- ledger: sources/2.txt" in call["prompt"] and "월세 세액공제" in call["prompt"]
    cites = chat_repo.get_ask(me_conn, aid)["answer"]["citations"]
    assert [c["verified"] for c in cites] == [True, True, False]  # checked against the whole text of its file
    assert (cites[0]["doc_title"], cites[0]["doc_url"]) == ("월세 안내", "https://x/a")
    assert (cites[1]["doc_title"], cites[1]["doc_url"]) == (None, None)  # that source names no document


def test_an_app_that_cannot_hand_over_its_sources_fails_the_answer(life_home, me_conn, monkeypatch):
    def broken(ctx, question, subject):
        raise RuntimeError("no documents today")

    monkeypatch.setitem(registry._apps, "broken", registry.App(key="broken", name="고장", icon="·", color="gray",
                                                               url="/broken", answer_context=broken))
    aid = ask.submit_question("질문")
    fp = FakeProvider(answer())
    assert ask.process_next(fp) is True
    row = chat_repo.get_ask(me_conn, aid)
    assert row["status"] == "error" and "답변을 만들지 못했습니다" in row["error"] and fp.calls == []


def test_process_next_error_message(life_home, me_conn):
    aid = ask.submit_question("질문")
    assert ask.process_next(FakeProvider({"ask": LLMError("down")})) is True
    row = chat_repo.get_ask(me_conn, aid)
    assert row["status"] == "error" and "답변을 만들지 못했습니다" in row["error"]


@pytest.fixture
def stop():
    yield
    ask.stop_worker()


def wait_for(fn, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def test_worker_idempotent_and_never_dies(life_home, me_conn, stop, monkeypatch):
    real = ask.process_next
    state = {"n": 0}

    def flaky(provider=None):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("boom")
        return real(provider)

    monkeypatch.setattr(ask, "process_next", flaky)
    ask.start_worker(0.05)
    t = ask._thread
    ask.start_worker(0.05)
    assert ask._thread is t and t.daemon
    aid = ask.submit_question("질문")
    # the fake provider from settings has no 'ask' response -> a Korean error, not a dead worker
    assert wait_for(lambda: chat_repo.get_ask(me_conn, aid)["status"] == "error")
    assert "답변을 만들지 못했습니다" in chat_repo.get_ask(me_conn, aid)["error"]
    assert t.is_alive()
