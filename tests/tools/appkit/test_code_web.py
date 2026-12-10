"""The app page's 자동 작업 · 계정 sheet, the frame's life.call, and 만들기 on a 기획서 (web)."""
from __future__ import annotations

from life.tools.appkit import code as app_code
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.assistant.chat import chat

from tests.tools.appkit.test_code import CODE, watch_spec
from tests.support.web import XLIFE


def test_jobs_accounts_and_calls(client, me_conn):
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    page = client.get(f"/apps/{app_id}").text
    assert "data-app-code" in page and "자동 작업 · 계정" in page
    r = client.get(f"/api/apps/{app_id}/jobs", headers=XLIFE).json()
    assert r["has_code"] is False and r["jobs"][0]["label"] == "빈자리 확인" and r["jobs"][0]["last"] is None
    assert client.post(f"/api/apps/{app_id}/call/count", json={"args": {}}, headers=XLIFE).status_code == 500

    app_code.write_code(app_id, CODE)
    assert client.post(f"/api/apps/{app_id}/call/count", json={"args": {}}, headers=XLIFE).json() == {
        "ok": True, "result": {"found": 0}}
    run = client.post(f"/api/apps/{app_id}/jobs/check/run", headers=XLIFE).json()
    assert run["ok"] is True
    assert client.get(f"/api/apps/{app_id}/jobs", headers=XLIFE).json()["jobs"][0]["last"]["ok"] is True

    accounts = client.get(f"/api/apps/{app_id}/accounts", headers=XLIFE).json()["accounts"]
    assert accounts[0]["filled"] is False
    assert client.post(f"/api/apps/{app_id}/accounts/camp", json={"values": {"id": "me"}},
                       headers=XLIFE).status_code == 400
    assert client.post(f"/api/apps/{app_id}/accounts/camp", json={"values": {"id": "me", "password": "pw"}},
                       headers=XLIFE).status_code == 200
    shown = client.get(f"/api/apps/{app_id}/accounts", headers=XLIFE).text
    assert '"filled":true' in shown.replace(" ", "") and "pw" not in shown
    client.post(f"/api/apps/{app_id}/accounts/camp/delete", headers=XLIFE)
    assert client.get(f"/api/apps/{app_id}/accounts", headers=XLIFE).json()["accounts"][0]["filled"] is False


def test_building_from_a_plan_starts_one_turn(client, me_conn):
    spec = watch_spec(jobs=[], actions=[], accounts=[])
    turn_id = chat_repo.create_chat_turn(me_conn, "캠핑 앱")
    chat_repo.finish_chat_turn(me_conn, turn_id, reply={
        **chat._empty_reply("이렇게 만들게요."), "build_plan": {"request": "캠핑", "spec": spec, "summary": ["찾은 자리"],
                                              "features": ["빈자리 확인"], "seed": [], "brief": "", "code_brief": "",
                                              "shared": False}})
    page = client.get("/chat").text
    assert "기획서" in page and "data-plan-build" in page and "빈자리 확인" in page
    r = client.post(f"/api/chat/{turn_id}/plan/build", headers=XLIFE)
    assert r.status_code == 200
    made = chat_repo.get_chat_turn(me_conn, r.json()["turn_id"])
    assert made["plan_turn"] == turn_id
    assert client.post(f"/api/chat/{turn_id}/plan/build", headers=XLIFE).status_code == 400  # once
    assert "이 기획서로 만들기 시작했어요" in client.get("/chat").text
