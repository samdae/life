from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core import push
from life.assistant.chat import repo as chat_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core.db import kv


def iso_ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- profile ---------------------------------------------------------------------------------


def test_profile_set_get_delete_hash(me_conn):
    assert profile_repo.get_profile(me_conn) == {}
    empty_hash = profile_repo.profile_hash(me_conn)
    assert empty_hash == hashlib.sha256(b"{}").hexdigest()
    h = profile_repo.set_profile_values(me_conn, {"b": [1, 2], "a": "한글", "c": True})
    assert profile_repo.get_profile(me_conn) == {"a": "한글", "b": [1, 2], "c": True}
    expected = json.dumps({"a": "한글", "b": [1, 2], "c": True}, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
    assert h == hashlib.sha256(expected.encode("utf-8")).hexdigest() == profile_repo.profile_hash(me_conn)
    assert "한글" in me_conn.execute("SELECT value_json FROM profile WHERE key='a'").fetchone()[0]
    h2 = profile_repo.set_profile_values(me_conn, {"a": None, "zzz": None, "c": False})
    assert profile_repo.get_profile(me_conn) == {"b": [1, 2], "c": False}  # False is a value, not a delete
    assert h2 != h
    src = me_conn.execute("SELECT source FROM profile WHERE key='b'").fetchone()[0]
    assert src == "user"
    profile_repo.set_profile_values(me_conn, {"b": [3]}, source="question")
    assert me_conn.execute("SELECT source FROM profile WHERE key='b'").fetchone()[0] == "question"


# --- questions -------------------------------------------------------------------------------


def test_open_question_with_field_key_rules(me_conn):
    q = benefit_repo.open_question(me_conn, text="소득이?", field_key="income", why="아이템")
    assert isinstance(q, int)
    assert benefit_repo.open_question(me_conn, text="다른 문장", field_key="income") is None  # open
    benefit_repo.dismiss_question(me_conn, q)
    assert benefit_repo.open_question(me_conn, text="다른 문장", field_key="income") is None  # dismissed
    q2 = benefit_repo.open_question(me_conn, text="나이?", field_key="age")
    benefit_repo.answer_question(me_conn, q2, 30)  # fills profile
    assert benefit_repo.open_question(me_conn, text="나이?", field_key="age") is None  # in profile
    # answered question without profile value (deleted again) may be asked again
    profile_repo.set_profile_values(me_conn, {"age": None})
    assert benefit_repo.open_question(me_conn, text="나이?", field_key="age") is not None


def test_open_question_without_field_key_rules(me_conn):
    q = benefit_repo.open_question(me_conn, text="자유 질문", item_id=5)
    assert q is not None
    assert benefit_repo.open_question(me_conn, text="자유 질문", item_id=6) is None  # same text, any status
    benefit_repo.answer_question(me_conn, q, "답")
    assert benefit_repo.open_question(me_conn, text="자유 질문") is None
    q2 = benefit_repo.open_question(me_conn, text="다른 질문", item_id=7)
    benefit_repo.dismiss_question(me_conn, q2)
    assert benefit_repo.open_question(me_conn, text="또 다른 질문", item_id=7) is None  # dismissed for item
    assert benefit_repo.open_question(me_conn, text="또 다른 질문", item_id=8) is not None
    assert benefit_repo.open_question(me_conn, text="질문 X") is not None  # no item_id: not blocked
    # a dismissed question with a field key does not block free questions of that item
    q3 = benefit_repo.open_question(me_conn, text="필드 질문", field_key="k", item_id=9)
    benefit_repo.dismiss_question(me_conn, q3)
    assert benefit_repo.open_question(me_conn, text="자유 9", item_id=9) is not None


def test_question_listing_and_answers(me_conn):
    a = benefit_repo.open_question(me_conn, text="a", field_key="income")
    b = benefit_repo.open_question(me_conn, text="b")
    c = benefit_repo.open_question(me_conn, text="c")
    assert [q["id"] for q in benefit_repo.list_questions(me_conn)] == [c, b, a]  # newest first
    benefit_repo.answer_question(me_conn, a, 5000)
    q = benefit_repo.get_question(me_conn, a)
    assert q["status"] == "answered" and q["answer"] == 5000 and q["answered_at"]
    assert "answer_json" not in q
    assert profile_repo.get_profile(me_conn) == {"income": 5000}
    assert me_conn.execute("SELECT source FROM profile WHERE key='income'").fetchone()[0] == "question"
    benefit_repo.dismiss_question(me_conn, b)
    assert benefit_repo.get_question(me_conn, b)["status"] == "dismissed"
    assert [x["id"] for x in benefit_repo.list_questions(me_conn)] == [c]
    assert len(benefit_repo.list_questions(me_conn, status=None)) == 3
    assert [x["id"] for x in benefit_repo.list_questions(me_conn, status="dismissed")] == [b]
    assert benefit_repo.get_question(me_conn, 999) is None
    with pytest.raises(KeyError):
        benefit_repo.answer_question(me_conn, 999, 1)


def test_answer_question_without_field_deletes_item_matches(me_conn):
    for item_id in (1, 2):
        benefit_repo.save_match(me_conn, item_id=item_id, item_version=1, profile_hash="h", verdict="해당",
                        stage="llm", why="w")
    q = benefit_repo.open_question(me_conn, text="질문", item_id=1)
    benefit_repo.answer_question(me_conn, q, "예")
    assert benefit_repo.get_match(me_conn, 1, 1) is None
    assert benefit_repo.get_match(me_conn, 2, 1) is not None
    assert profile_repo.get_profile(me_conn) == {}
    # no field and no item: nothing else happens
    q2 = benefit_repo.open_question(me_conn, text="질문2")
    benefit_repo.answer_question(me_conn, q2, {"x": 1})
    assert benefit_repo.get_question(me_conn, q2)["answer"] == {"x": 1}
    assert benefit_repo.get_match(me_conn, 2, 1) is not None


# --- points and matches ----------------------------------------------------------------------


def test_points(me_conn):
    assert benefit_repo.get_point(me_conn, "h") is None
    benefit_repo.save_point(me_conn, "h", "- 메모")
    assert benefit_repo.get_point(me_conn, "h") == "- 메모"
    benefit_repo.save_point(me_conn, "h", "- 새 메모")
    assert benefit_repo.get_point(me_conn, "h") == "- 새 메모"
    assert me_conn.execute("SELECT COUNT(*) FROM points").fetchone()[0] == 1


def test_match_upsert_and_decoding(me_conn):
    mid = benefit_repo.save_match(me_conn, item_id=1, item_version=1, profile_hash="h1", verdict="불확실",
                          stage="llm", why="이유", deps={"income": None, "age": 30},
                          headline="헤드", todo=[{"text": "할 일", "due": None}],
                          missing=[{"field": "income", "question": "?"}], importance=1,
                          unverified=True)
    m = benefit_repo.get_match(me_conn, 1, 1)
    assert m["id"] == mid
    assert m["deps"] == {"income": None, "age": 30} and m["todo"][0]["text"] == "할 일"
    assert m["missing"] == [{"field": "income", "question": "?"}]
    assert m["unverified"] is True and m["importance"] == 1 and m["headline"] == "헤드"
    assert not {"deps_json", "todo_json", "missing_json"} & set(m)

    me_conn.execute("UPDATE matches SET created_at='2020-01-01T00:00:00Z'")
    me_conn.commit()
    mid2 = benefit_repo.save_match(me_conn, item_id=1, item_version=1, profile_hash="h2", verdict="해당",
                           stage="prefilter", why="새 이유")
    assert mid2 == mid
    m = benefit_repo.get_match(me_conn, 1, 1)
    assert m["verdict"] == "해당" and m["profile_hash"] == "h2"
    assert m["deps"] == {} and m["todo"] == [] and m["missing"] == [] and m["unverified"] is False
    assert m["headline"] is None and m["importance"] == 2
    assert m["created_at"] > "2020-01-01T00:00:00Z"  # refreshed on every write
    assert me_conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    benefit_repo.save_match(me_conn, item_id=1, item_version=2, profile_hash="h", verdict="비해당",
                    stage="prefilter", why="w")
    assert me_conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 2
    assert benefit_repo.get_match(me_conn, 9, 9) is None


def test_list_and_delete_matches(me_conn):
    benefit_repo.save_match(me_conn, item_id=1, item_version=1, profile_hash="h", verdict="해당", stage="llm", why="w")
    benefit_repo.save_match(me_conn, item_id=2, item_version=1, profile_hash="h", verdict="비해당", stage="prefilter", why="w")
    benefit_repo.save_match(me_conn, item_id=1, item_version=2, profile_hash="h", verdict="불확실", stage="llm", why="w")
    me_conn.execute("UPDATE matches SET created_at='2020-01-01T00:00:00Z' WHERE item_id=2")
    me_conn.commit()
    assert len(benefit_repo.list_matches(me_conn)) == 3
    assert {m["verdict"] for m in benefit_repo.list_matches(me_conn, verdicts=("해당", "불확실"))} == {"해당", "불확실"}
    assert benefit_repo.list_matches(me_conn, verdicts=()) == []
    assert [m["item_id"] for m in benefit_repo.list_matches(me_conn, since="2021-01-01T00:00:00Z")] == [1, 1]
    assert benefit_repo.list_matches(me_conn, verdicts=("비해당",), since="2021-01-01T00:00:00Z") == []
    assert benefit_repo.delete_matches_for_item(me_conn, 1) == 2
    assert benefit_repo.delete_matches_for_item(me_conn, 1) == 0
    assert [m["item_id"] for m in benefit_repo.list_matches(me_conn)] == [2]


# --- item states -----------------------------------------------------------------------------


def test_item_states(me_conn):
    assert benefit_repo.get_item_states(me_conn) == {}
    benefit_repo.set_item_state(me_conn, 3, "later", snooze_until="2026-12-10")
    benefit_repo.set_item_state(me_conn, 4, "done")
    states = benefit_repo.get_item_states(me_conn)
    assert states[3]["state"] == "later" and states[3]["snooze_until"] == "2026-12-10"
    assert states[4]["snooze_until"] is None
    benefit_repo.set_item_state(me_conn, 3, "ignored")  # upsert clears the snooze
    assert benefit_repo.get_item_states(me_conn)[3] == {**benefit_repo.get_item_states(me_conn)[3], "state": "ignored",
                                                "snooze_until": None}
    benefit_repo.set_item_state(me_conn, 3, None)
    assert set(benefit_repo.get_item_states(me_conn)) == {4}


# --- briefings -------------------------------------------------------------------------------


def test_briefings(me_conn):
    assert benefit_repo.get_briefing(me_conn) is None
    b1 = benefit_repo.save_briefing(me_conn, day="2026-12-01", kind="daily", title="12월 1일", body={"a": "한"},
                            entry_count=1, notify_count=1)
    b2 = benefit_repo.save_briefing(me_conn, day="2026-12-02", kind="daily", title="12월 2일", body={"a": 2},
                            entry_count=2, notify_count=0)
    w = benefit_repo.save_briefing(me_conn, day="2026-12-03", kind="weekly", title="주간", body={},
                           entry_count=0, notify_count=0)
    assert benefit_repo.get_briefing(me_conn)["id"] == b2  # latest daily
    assert benefit_repo.get_briefing(me_conn, kind="weekly")["id"] == w
    assert benefit_repo.get_briefing(me_conn, day="2026-12-01")["body"] == {"a": "한"}
    assert "body_json" not in benefit_repo.get_briefing(me_conn, day="2026-12-01")
    assert benefit_repo.get_briefing(me_conn, day="2026-12-01", kind="weekly") is None
    assert benefit_repo.get_briefing_by_id(me_conn, b1)["title"] == "12월 1일"
    assert benefit_repo.get_briefing_by_id(me_conn, 999) is None
    assert benefit_repo.previous_briefing(me_conn, before_day="2026-12-02")["id"] == b1
    assert benefit_repo.previous_briefing(me_conn, before_day="2026-12-01") is None
    assert benefit_repo.previous_briefing(me_conn, before_day="2026-12-31", kind="weekly")["id"] == w
    assert [b["id"] for b in benefit_repo.list_briefings(me_conn)] == [w, b2, b1]
    assert len(benefit_repo.list_briefings(me_conn, limit=1)) == 1

    benefit_repo.mark_briefing_pushed(me_conn, b2)
    pushed = benefit_repo.get_briefing_by_id(me_conn, b2)["pushed_at"]
    assert pushed
    again = benefit_repo.save_briefing(me_conn, day="2026-12-02", kind="daily", title="새 제목", body={"a": 3},
                               entry_count=5, notify_count=2)
    assert again == b2
    row = benefit_repo.get_briefing_by_id(me_conn, b2)
    assert row["pushed_at"] == pushed and row["title"] == "새 제목" and row["body"] == {"a": 3}
    assert (row["entry_count"], row["notify_count"]) == (5, 2)


# --- push ------------------------------------------------------------------------------------


def test_subscriptions(me_conn):
    s1 = push.upsert_subscription(me_conn, endpoint="https://p/1", p256dh="k", auth="a", user_agent="ua")
    s1b = push.upsert_subscription(me_conn, endpoint="https://p/1", p256dh="k2", auth="a2")
    assert s1 == s1b
    push.upsert_subscription(me_conn, endpoint="https://p/2", p256dh="k", auth="a")
    subs = push.list_subscriptions(me_conn)
    assert [s["endpoint"] for s in subs] == ["https://p/1", "https://p/2"]
    assert subs[0]["p256dh"] == "k2"
    push.mark_subscription_result(me_conn, "https://p/1", ok=False)
    push.mark_subscription_result(me_conn, "https://p/1", ok=False)
    assert push.list_subscriptions(me_conn)[0]["fail_count"] == 2
    push.mark_subscription_result(me_conn, "https://p/1", ok=True)
    first = push.list_subscriptions(me_conn)[0]
    assert first["fail_count"] == 0 and first["last_ok_at"]
    push.delete_subscription(me_conn, "https://p/1")
    assert [s["endpoint"] for s in push.list_subscriptions(me_conn)] == ["https://p/2"]


# --- asks ------------------------------------------------------------------------------------


def test_asks_claim_order_and_finish(me_conn):
    assert chat_repo.claim_next_ask(me_conn) is None
    a = chat_repo.create_ask(me_conn, "첫째", item_id=3)
    b = chat_repo.create_ask(me_conn, "둘째")
    assert chat_repo.get_ask(me_conn, a)["status"] == "queued"
    first = chat_repo.claim_next_ask(me_conn)
    assert first["id"] == a and first["status"] == "running" and first["item_id"] == 3
    assert not me_conn.in_transaction
    assert chat_repo.claim_next_ask(me_conn)["id"] == b
    assert chat_repo.claim_next_ask(me_conn) is None
    chat_repo.finish_ask(me_conn, a, answer={"answer": "답", "n": "한글"})
    done = chat_repo.get_ask(me_conn, a)
    assert done["status"] == "done" and done["answer"]["answer"] == "답" and done["finished_at"]
    assert "answer_json" not in done
    chat_repo.finish_ask(me_conn, b, error="실패")
    err = chat_repo.get_ask(me_conn, b)
    assert err["status"] == "error" and err["error"] == "실패" and err["answer"] is None
    assert [x["id"] for x in chat_repo.list_asks(me_conn)] == [b, a]
    assert len(chat_repo.list_asks(me_conn, limit=1)) == 1
    assert chat_repo.get_ask(me_conn, 999) is None


def test_requeue_stale_asks(me_conn):
    old = chat_repo.create_ask(me_conn, "old")
    fresh = chat_repo.create_ask(me_conn, "fresh")
    queued_old = chat_repo.create_ask(me_conn, "queued")
    chat_repo.claim_next_ask(me_conn)
    chat_repo.claim_next_ask(me_conn)
    me_conn.execute("UPDATE asks SET created_at=? WHERE id IN (?, ?)", (iso_ago(minutes=45), old, queued_old))
    me_conn.commit()
    assert chat_repo.requeue_stale_asks(me_conn) == 1
    assert chat_repo.get_ask(me_conn, old)["status"] == "queued"
    assert chat_repo.get_ask(me_conn, fresh)["status"] == "running"
    assert chat_repo.get_ask(me_conn, queued_old)["status"] == "queued"
    assert chat_repo.requeue_stale_asks(me_conn, older_than_minutes=0) in (0, 1)  # fresh may be same second
    assert chat_repo.claim_next_ask(me_conn)["id"] == old


# --- runs ------------------------------------------------------------------------------------


def test_runs(me_conn):
    assert runs_repo.has_running_run(me_conn, "daily") is False
    r = runs_repo.start_run(me_conn, "daily")
    assert runs_repo.has_running_run(me_conn, "daily") is True
    assert runs_repo.has_running_run(me_conn, "other") is False
    me_conn.execute("UPDATE runs SET started_at=? WHERE id=?", (iso_ago(hours=7), r))
    me_conn.commit()
    assert runs_repo.has_running_run(me_conn, "daily") is False  # crashed run does not block
    assert runs_repo.has_running_run(me_conn, "daily", max_age_hours=8) is True
    me_conn.execute("UPDATE runs SET started_at=? WHERE id=?", (iso_ago(minutes=5), r))
    me_conn.commit()
    assert runs_repo.has_running_run(me_conn, "daily") is True
    runs_repo.finish_run(me_conn, r, status="partial", stats={"x": "한글"}, error="e")
    assert runs_repo.has_running_run(me_conn, "daily") is False
    r2 = runs_repo.start_run(me_conn, "daily")
    runs = runs_repo.list_runs(me_conn)
    assert [x["id"] for x in runs] == [r2, r]
    done = runs[1]
    assert done["status"] == "partial" and done["stats"] == {"x": "한글"} and done["finished_at"]
    assert "stats_json" not in done
    assert len(runs_repo.list_runs(me_conn, limit=1)) == 1


def test_run_of_a_process_that_is_gone_does_not_block(me_conn):
    import subprocess
    import sys

    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    r = runs_repo.start_run(me_conn, "daily")
    assert runs_repo.list_runs(me_conn)[0]["stats"]["pid"] > 0
    assert runs_repo.has_running_run(me_conn, "daily") is True  # this process is alive
    me_conn.execute("UPDATE runs SET stats_json=? WHERE id=?", ('{"pid": %d}' % gone.pid, r))
    me_conn.commit()
    assert runs_repo.has_running_run(me_conn, "daily") is False
    row = runs_repo.list_runs(me_conn)[0]
    assert row["status"] == "error" and row["finished_at"] and "끊겼" in row["error"]
    # a row without a process id (written by an older version) still counts as running
    r2 = runs_repo.start_run(me_conn, "daily")
    me_conn.execute("UPDATE runs SET stats_json='{}' WHERE id=?", (r2,))
    me_conn.commit()
    assert runs_repo.has_running_run(me_conn, "daily") is True


# --- kv --------------------------------------------------------------------------------------


def test_kv(me_conn):
    assert kv.get(me_conn, "k") is None
    assert kv.get(me_conn, "k", "dflt") == "dflt"
    kv.set(me_conn, "k", "v1")
    kv.set(me_conn, "k", "v2")
    assert kv.get(me_conn, "k") == "v2"
    kv.delete(me_conn, "k")
    assert kv.get(me_conn, "k") is None
    kv.delete(me_conn, "k")
