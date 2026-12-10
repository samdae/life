"""먼저 말 거는 비서 on the web: the chat bubble, its buttons, settings and the home notice."""

from __future__ import annotations

from life.core import config
from life.assistant.suggest import nudge

from tests.support.web import XLIFE


def bundle(conn, *items):
    return nudge._save(conn, day=config.today_local().isoformat(), kind="bundle", intro="민수님, 찾아온 게 있어요.",
                       items=list(items))


IDEA = {"kind": "app_idea", "topic": "app:장보기", "title": "장보기 앱 만들어 드릴까요?", "body": "자주 사는 걸 기억해요.",
        "why": "장보기를 두 번 부탁하셔서", "say": "장보기 앱 만들어줘", "score": 0.8}
CARE = {"kind": "app_care", "topic": "care:idle:1", "title": "이사 준비 14일째 기록이 없어요", "body": "남은 일 2개.",
        "url": "/apps/1", "score": 0.6}


def test_the_chat_shows_the_message_with_its_buttons_and_it_counts_as_seen(client, me_conn):
    nudge_id = bundle(me_conn, IDEA, CARE)
    home = client.get("/apps").text
    assert "data-nudge-notice" in home and f"/chat#nudge-{nudge_id}" in home
    page = client.get("/chat").text
    assert f'id="nudge-{nudge_id}"' in page and "비서가 먼저 찾아왔어요" in page
    assert 'data-say-now="장보기 앱 만들어줘"' in page and 'href="/apps/1" data-nudge-react="acted"' in page
    assert "장보기를 두 번 부탁하셔서" in page and "data-nudge-less" in page
    assert nudge.get_nudge(me_conn, nudge_id)["seen_at"]
    assert "data-nudge-notice" not in client.get("/apps").text


def test_the_buttons_answer_and_dismissed_stays_quiet(client, me_conn):
    nudge_id = bundle(me_conn, IDEA)
    item = nudge.get_nudge(me_conn, nudge_id)["items"][0]["id"]
    r = client.post(f"/api/nudges/items/{item}/react", json={"reaction": "dismissed"}, headers=XLIFE)
    assert r.json() == {"ok": True, "reaction": "dismissed"}
    assert "한 달 동안 이런 건 가져오지 않을게요" in client.get("/chat").text
    assert client.post(f"/api/nudges/items/{item}/react", json={"reaction": "x"}, headers=XLIFE).status_code == 400
    assert client.post("/api/nudges/items/999/react", json={"reaction": "liked"}, headers=XLIFE).status_code == 404
    r = client.post(f"/api/nudges/{nudge_id}/less", headers=XLIFE)
    assert r.json()["ok"] and r.json()["cap"] == 1  # the first weeks' 3, one step less
    assert client.post("/api/nudges/999/less", headers=XLIFE).status_code == 404


def test_the_intro_answer_and_the_settings(client, me_conn):
    intro = nudge._save(me_conn, day=config.today_local().isoformat(), kind="intro", intro="먼저 찾아와도 될까요?",
                        items=[])
    assert 'data-nudge-level="sometimes"' in client.get("/chat").text
    r = client.post("/api/prefs/nudge", json={"level": "sometimes", "nudge_id": intro}, headers=XLIFE)
    assert r.json()["level"] == "sometimes"
    assert nudge.get_nudge(me_conn, intro)["answered_at"]
    assert 'data-nudge-level="sometimes"' not in client.get("/chat").text
    page = client.get("/settings").text
    assert 'id="assistant"' in page and 'value="sometimes" checked' in page
    r = client.post("/api/prefs/nudge", json={"kinds": ["benefit"]}, headers=XLIFE)
    assert r.json()["kinds"] == ["benefit"]
    assert client.post("/api/prefs/nudge", json={"level": "loud"}, headers=XLIFE).status_code == 400
    assert client.post("/api/prefs/nudge", json={"kinds": ["spam"]}, headers=XLIFE).status_code == 400
    assert client.post("/api/prefs/nudge", json={}, headers=XLIFE).status_code == 400
