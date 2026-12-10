import time

import pytest

from life.assistant.chat import repo as chat_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError
from life.assistant.chat import ask

QUOTE = "월세액의 15%를 세액공제"


def answer(**over):
    r = {"answer": "공제됩니다.", "citations": [{"file": "sources/1.txt", "quote": QUOTE}],
         "uncertain": False, "missing": [{"field": None, "question": "월세는?"}], "followups": ["더?"]}
    r.update(over)
    return {"ask": r}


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
