"""Every JSON route of the built-in pages (each domain's chapter under docs/impl/ lists its own)."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest

from life.core import actions
from life.core.config import today_local
from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo
from life.assistant.chat import repo as chat_repo
from life.core import push
from life.apps.benefits.repo import runs as runs_repo
from life.apps.benefits import runner as benefit_runner
from life.apps.benefits import views as benefit_views
from life.assistant.chat import routes as chat_routes

XLIFE = {"X-Life": "1"}


# --- item state ---------------------------------------------------------------------------------


def test_item_state_done_and_clear(client, me_conn, seeded):
    item_id = seeded["item_id"]
    r = client.post(f"/api/items/{item_id}/state", json={"state": "done"}, headers=XLIFE)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert benefit_repo.get_item_states(me_conn)[item_id]["state"] == "done"
    r = client.post(f"/api/items/{item_id}/state", json={"state": None}, headers=XLIFE)
    assert r.status_code == 200
    assert item_id not in benefit_repo.get_item_states(me_conn)


def test_item_state_later_sets_snooze_date(client, me_conn, seeded):
    item_id = seeded["item_id"]
    r = client.post(f"/api/items/{item_id}/state", json={"state": "later", "snooze_days": 3},
                    headers=XLIFE)
    expected = (today_local() + timedelta(days=3)).isoformat()
    assert r.json()["snooze_until"] == expected
    assert benefit_repo.get_item_states(me_conn)[item_id]["snooze_until"] == expected
    # default is a week
    client.post(f"/api/items/{item_id}/state", json={"state": "later"}, headers=XLIFE)
    assert benefit_repo.get_item_states(me_conn)[item_id]["snooze_until"] == \
        (today_local() + timedelta(days=7)).isoformat()


def test_item_state_validation(client, seeded):
    item_id = seeded["item_id"]
    url = f"/api/items/{item_id}/state"
    assert client.post(url, json={"state": "bogus"}, headers=XLIFE).status_code == 400
    assert client.post(url, json={}, headers=XLIFE).status_code == 400
    assert client.post(url, json=[1], headers=XLIFE).status_code == 400
    assert client.post(url, json={"state": "later", "snooze_days": 0}, headers=XLIFE).status_code == 400
    assert client.post(url, json={"state": "later", "snooze_days": "x"}, headers=XLIFE).status_code == 400
    assert client.post("/api/items/9999/state", json={"state": "done"},
                       headers=XLIFE).status_code == 404
    assert client.post(url, content="not json", headers={**XLIFE, "Content-Type": "application/json"}
                       ).status_code == 400


# --- questions ----------------------------------------------------------------------------------


def test_answer_question_with_field_key_writes_profile(client, me_conn):
    qid = benefit_repo.open_question(me_conn, text="월세는 얼마인가요?", field_key="monthly_rent")
    r = client.post(f"/api/questions/{qid}/answer", json={"value": "650,000"}, headers=XLIFE)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["profile_hash"] == profile_repo.profile_hash(me_conn)
    assert profile_repo.get_profile(me_conn)["monthly_rent"] == 650000
    assert benefit_repo.get_question(me_conn, qid)["status"] == "answered"


def test_answer_question_validates_field_value(client, me_conn):
    qid = benefit_repo.open_question(me_conn, text="결혼 상태는?", field_key="marital_status")
    r = client.post(f"/api/questions/{qid}/answer", json={"value": "모름"}, headers=XLIFE)
    assert r.status_code == 400
    assert "목록" in r.json()["error"]
    r = client.post(f"/api/questions/{qid}/answer", json={"value": ""}, headers=XLIFE)
    assert r.status_code == 400
    assert benefit_repo.get_question(me_conn, qid)["status"] == "open"
    assert "marital_status" not in profile_repo.get_profile(me_conn)


def test_answer_free_text_question_rejudges_item(client, me_conn, seeded):
    item_id = seeded["item_id"]
    benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="x", verdict="불확실",
                       stage="llm", why="모르겠음")
    qid = benefit_repo.open_question(me_conn, text="전입신고를 하셨나요?", item_id=item_id)
    r = client.post(f"/api/questions/{qid}/answer", json={"value": "  네, 했어요  "}, headers=XLIFE)
    assert r.status_code == 200
    assert benefit_repo.get_question(me_conn, qid)["answer"] == "네, 했어요"
    assert benefit_repo.latest_match_for_item(me_conn, item_id) is None
    qid2 = benefit_repo.open_question(me_conn, text="다른 질문")
    assert client.post(f"/api/questions/{qid2}/answer", json={"value": "  "},
                       headers=XLIFE).status_code == 400
    assert client.post(f"/api/questions/{qid2}/answer", json={"value": 3},
                       headers=XLIFE).status_code == 400
    assert client.post(f"/api/questions/{qid2}/answer", json={}, headers=XLIFE).status_code == 400


def test_answer_question_errors(client, me_conn):
    assert client.post("/api/questions/999/answer", json={"value": "x"},
                       headers=XLIFE).status_code == 404
    qid = benefit_repo.open_question(me_conn, text="질문", field_key="isa_account")
    assert client.post(f"/api/questions/{qid}/answer", json={"value": True},
                       headers=XLIFE).status_code == 200
    assert client.post(f"/api/questions/{qid}/answer", json={"value": False},
                       headers=XLIFE).status_code == 409


def test_dismiss_question(client, me_conn):
    qid = benefit_repo.open_question(me_conn, text="질문", field_key="isa_account")
    r = client.post(f"/api/questions/{qid}/dismiss", headers=XLIFE)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert benefit_repo.get_question(me_conn, qid)["status"] == "dismissed"
    assert client.post("/api/questions/999/dismiss", headers=XLIFE).status_code == 404


# --- profile ------------------------------------------------------------------------------------


def test_profile_save_valid_values(client, me_conn):
    values = {"birth_year": "1990", "gender": "여성", "monthly_rent": "1,200,000",
              "disabled_self": False, "employment_types": ["정규직 근로자"],
              "children_birth_years": [], "job_start_date": "2020-03-02",
              "expected_birth_month": "2027-04", "focus_note": "  월세  "}
    r = client.put("/api/profile", json={"values": values}, headers=XLIFE)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["errors"] == {}
    assert body["profile_hash"] == profile_repo.profile_hash(me_conn)
    profile = profile_repo.get_profile(me_conn)
    assert profile["birth_year"] == 1990
    assert profile["monthly_rent"] == 1200000
    assert profile["disabled_self"] is False
    assert profile["children_birth_years"] == []
    assert profile["focus_note"] == "월세"
    assert body["saved"]["monthly_rent"] == 1200000


def test_profile_null_deletes_key(client, me_conn):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990, "gender": "남성"})
    r = client.put("/api/profile", json={"values": {"birth_year": None, "gender": ""}},
                   headers=XLIFE)
    assert r.status_code == 200
    assert profile_repo.get_profile(me_conn) == {}


def test_profile_invalid_value_saves_nothing(client, me_conn):
    r = client.put("/api/profile",
                   json={"values": {"birth_year": "1990", "monthly_rent": "abc", "gender": "외계인",
                                    "nope": 1, "age": 30}},
                   headers=XLIFE)
    assert r.status_code == 400
    body = r.json()
    assert body["ok"] is False
    assert set(body["errors"]) == {"monthly_rent", "gender", "nope", "age"}
    assert body["errors"]["monthly_rent"] == "숫자를 입력하세요"
    assert profile_repo.get_profile(me_conn) == {}


def test_profile_bad_payload(client):
    assert client.put("/api/profile", json={"values": [1]}, headers=XLIFE).status_code == 400
    assert client.put("/api/profile", json={}, headers=XLIFE).status_code == 400
    assert client.put("/api/profile", json={"values": {}}, headers=XLIFE).json()["ok"] is True


# --- ask ----------------------------------------------------------------------------------------


def test_ask_create_uses_wrapper(client, seeded, monkeypatch):
    calls = []

    def fake(question, item_id, member_id):
        calls.append((question, item_id, member_id))
        return 7

    monkeypatch.setattr(chat_routes, "_submit_question", fake)
    r = client.post("/api/ask", json={"question": "  월세 공제가 뭔가요?  "}, headers=XLIFE)
    assert r.status_code == 200 and r.json() == {"id": 7}
    r = client.post("/api/ask", json={"question": "이 항목은?", "item_id": seeded["item_id"]},
                    headers=XLIFE)
    assert r.json() == {"id": 7}
    assert calls == [("월세 공제가 뭔가요?", None, 1), ("이 항목은?", seeded["item_id"], 1)]


def test_ask_validation(client, monkeypatch):
    monkeypatch.setattr(chat_routes, "_submit_question", lambda q, i, m: 1)
    assert client.post("/api/ask", json={"question": "   "}, headers=XLIFE).status_code == 400
    assert client.post("/api/ask", json={}, headers=XLIFE).status_code == 400
    assert client.post("/api/ask", json={"question": "x" * 2001}, headers=XLIFE).status_code == 400
    assert client.post("/api/ask", json={"question": "x", "item_id": "a"},
                       headers=XLIFE).status_code == 400
    assert client.post("/api/ask", json={"question": "x", "item_id": 9999},
                       headers=XLIFE).status_code == 404


def test_ask_unavailable_pipeline_answers_503(client, monkeypatch):
    def broken(question, item_id, member_id):
        raise RuntimeError("ask")

    monkeypatch.setattr(chat_routes, "_submit_question", broken)
    r = client.post("/api/ask", json={"question": "질문"}, headers=XLIFE)
    assert r.status_code == 503
    assert "질문 기능" in r.json()["error"]


def test_ask_get_returns_row(client, me_conn):
    ask_id = chat_repo.create_ask(me_conn, "질문")
    chat_repo.finish_ask(me_conn, ask_id, answer={"answer": "답", "citations": [], "uncertain": False,
                                                "missing": [], "followups": []})
    r = client.get(f"/api/ask/{ask_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "done" and body["answer"]["answer"] == "답"
    assert client.get("/api/ask/9999").status_code == 404


# --- push ---------------------------------------------------------------------------------------


def test_push_key_is_stable_uncompressed_point(client):
    first = client.get("/api/push/key").json()["key"]
    second = client.get("/api/push/key").json()["key"]
    assert first == second
    import base64

    raw = base64.urlsafe_b64decode(first + "=" * (-len(first) % 4))
    assert len(raw) == 65 and raw[0] == 4


SUB = {"endpoint": "https://push.example.test/abc", "keys": {"p256dh": "P", "auth": "A"}}


def test_push_subscribe_and_unsubscribe(client, me_conn):
    r = client.post("/api/push/subscribe", json=SUB, headers={**XLIFE, "User-Agent": "TestUA"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    subs = push.list_subscriptions(me_conn)
    assert len(subs) == 1 and subs[0]["endpoint"] == SUB["endpoint"]
    assert subs[0]["p256dh"] == "P" and subs[0]["user_agent"] == "TestUA"
    client.post("/api/push/subscribe", json=SUB, headers=XLIFE)
    assert len(push.list_subscriptions(me_conn)) == 1
    r = client.post("/api/push/unsubscribe", json={"endpoint": SUB["endpoint"]}, headers=XLIFE)
    assert r.json() == {"ok": True}
    assert push.list_subscriptions(me_conn) == []


@pytest.mark.parametrize("payload", [
    {}, {"endpoint": "http://insecure.test/x", "keys": {"p256dh": "P", "auth": "A"}},
    {"endpoint": "https://x.test/", "keys": {"p256dh": "P"}}, {"endpoint": "https://x.test/"},
    {"endpoint": 5, "keys": {}}, [],
])
def test_push_subscribe_rejects_bad_payload(client, me_conn, payload):
    r = client.post("/api/push/subscribe", json=payload, headers=XLIFE)
    assert r.status_code == 400
    assert push.list_subscriptions(me_conn) == []


def test_push_unsubscribe_rejects_bad_payload(client):
    assert client.post("/api/push/unsubscribe", json={}, headers=XLIFE).status_code == 400


def test_push_test_uses_fake_sender(client, me_conn, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "_send_one", lambda info, data, key, claims: sent.append((info, data)))
    assert client.post("/api/push/test", headers=XLIFE).json() == {"sent": 0, "removed": 0, "failed": 0}
    client.post("/api/push/subscribe", json=SUB, headers=XLIFE)
    r = client.post("/api/push/test", headers=XLIFE)
    assert r.json() == {"sent": 1, "removed": 0, "failed": 0}
    assert sent[0][0]["endpoint"] == SUB["endpoint"]
    assert push.list_subscriptions(me_conn)[0]["last_ok_at"]


def test_the_chat_says_of_a_test_push_what_the_card_says():
    """"했어요" is not all of it when no device got the notice: the chat tells which of the four it was."""
    def told(**counts):
        return actions.outcome(None, "push.test", {}, {"sent": 0, "removed": 0, "failed": 0, **counts})

    assert told(sent=2) == {"text": "테스트 알림을 보냈어요."}
    assert told(sent=1, failed=1) == {"text": "테스트 알림을 보냈어요."}
    assert told(removed=1) == {"text": "만료된 구독을 지웠어요. 알림을 다시 켜 주세요.", "url": "/settings#push"}
    assert told(failed=1) == {"text": "알림을 보내지 못했어요. 잠시 뒤에 다시 시도하세요."}
    assert told() == {"text": "등록된 기기가 없어요. 알림을 먼저 켜 주세요.", "url": "/settings#push"}


# --- run ----------------------------------------------------------------------------------------


def _join_run_thread():
    thread = benefit_runner.thread()
    if thread is not None:
        thread.join(5)


def test_run_starts_background_thread(client, monkeypatch):
    seen = []
    done = threading.Event()

    def fake(steps):
        seen.append(steps)
        done.set()

    monkeypatch.setattr(benefit_runner, "run_daily", fake)
    r = client.post("/api/run", json={"steps": ["point", "match", "brief"]}, headers=XLIFE)
    assert r.status_code == 200 and r.json() == {"started": True}
    assert done.wait(5)
    _join_run_thread()
    assert seen == [["point", "match", "brief"]]
    r = client.post("/api/run", headers=XLIFE)
    assert r.json() == {"started": True}
    _join_run_thread()
    assert seen[-1] is None


def test_run_not_started_while_daily_run_is_running(client, me_conn, monkeypatch):
    called = []
    monkeypatch.setattr(benefit_runner, "run_daily", lambda steps: called.append(steps))
    runs_repo.start_run(me_conn, "daily")
    r = client.post("/api/run", json={}, headers=XLIFE)
    assert r.json() == {"started": False}
    _join_run_thread()
    assert called == []


def test_run_validates_steps(client, monkeypatch):
    monkeypatch.setattr(benefit_runner, "run_daily", lambda steps: None)
    for steps in (["collect", "bogus"], [], "match", [1]):
        r = client.post("/api/run", json={"steps": steps}, headers=XLIFE)
        assert r.status_code == 400, steps


def test_run_thread_survives_a_failing_run(client, monkeypatch):
    def boom(steps):
        raise RuntimeError("boom")

    monkeypatch.setattr(benefit_runner, "run_daily", boom)
    assert client.post("/api/run", json={}, headers=XLIFE).json() == {"started": True}
    _join_run_thread()
    assert client.get("/healthz").status_code == 200


def test_run_status(client, me_conn):
    r = client.get("/api/run/status")
    assert r.json() == {"running": False, "runs": []}
    run_id = runs_repo.start_run(me_conn, "daily")
    body = client.get("/api/run/status").json()
    assert body["running"] is True and body["runs"][0]["id"] == run_id
    runs_repo.finish_run(me_conn, run_id, status="ok", stats={"a": 1})
    body = client.get("/api/run/status").json()
    assert body["running"] is False and body["runs"][0]["stats"] == {"a": 1}


def test_pending_count_is_safe_when_the_judging_fails(policy_conn, me_conn, monkeypatch):
    def broken(policy, me):
        raise RuntimeError("no judging")

    monkeypatch.setattr(benefit_views.match_mod, "pending_count", broken)
    assert benefit_views.pending_count(policy_conn, me_conn) == 0
    monkeypatch.setattr(benefit_views.match_mod, "pending_count", lambda p, m: 4)
    assert benefit_views.pending_count(policy_conn, me_conn) == 4


def test_unknown_api_route_is_json_404(client):
    r = client.get("/api/nothing")
    assert r.status_code == 404 and "error" in r.json()
