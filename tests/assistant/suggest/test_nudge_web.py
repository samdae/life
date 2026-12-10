"""먼저 말 거는 비서 on the web: the chat bubble, its buttons, settings and the home notice."""

from __future__ import annotations

from life.core import config
from life.assistant.suggest import nudge, repo

from tests.support.web import has_tag, XLIFE


def bundle(conn, *items):
    return repo.save(conn, day=config.today_local().isoformat(), kind="bundle", intro="민수님, 찾아온 게 있어요.",
                       items=list(items))


IDEA = {"kind": "app_idea", "topic": "app:장보기", "title": "장보기 앱 만들어 드릴까요?", "body": "자주 사는 걸 기억해요.",
        "why": "장보기를 두 번 부탁하셔서", "say": "장보기 앱 만들어줘", "score": 0.8}
SHARED = {"kind": "shared_app", "topic": "shared:1", "title": "엄마님이 만든 '장보기 같이' 앱이 있어요",
          "body": "한번 열어 보세요.", "url": "/apps/1", "score": 0.7}
# Rows of the two kinds that are gone (2026-12-10), as messages sent before still have them.
OLD_CARE = {"kind": "app_care", "topic": "care:idle:1", "title": "이사 준비 14일째 기록이 없어요", "body": "남은 일 2개.",
            "url": "/apps/1", "score": 0.6}
OLD_BENEFIT = {"kind": "benefit", "topic": "benefit:5", "title": "월세 세액공제", "body": "아직 안 보셨어요.",
               "url": "/items/5", "score": 0.7}
OLD_FINISH = {"kind": "app_care", "topic": "care:finish:2", "title": "'여행 준비' 거의 끝났어요", "body": "마무리할까요?",
              "say": "여행 준비 마무리해 줘", "score": 0.65}


def test_the_chat_shows_the_message_with_its_buttons_and_the_page_says_it_was_seen(client, me_conn):
    nudge_id = bundle(me_conn, IDEA, SHARED)
    home = client.get("/apps").text
    assert "data-nudge-notice" in home and f"/chat#nudge-{nudge_id}" in home
    page = client.raw("/chat").text  # the server's document, as a fetch ahead of a click gets it
    assert f"/chat#nudge-{nudge_id}" not in page and nudge.get_nudge(me_conn, nudge_id)["seen_at"] is None
    page = client.get("/chat").text  # drawn: the page says it was seen once it is on screen
    assert f'id="nudge-{nudge_id}" data-key="nudge-{nudge_id}" data-nudge="{nudge_id}" data-unseen="">' in page
    assert "비서가 먼저 찾아왔어요" in page
    assert 'data-say-now="장보기 앱 만들어줘"' in page and 'href="/apps/1" data-nudge-react="acted"' in page
    assert "장보기를 두 번 부탁하셔서" in page and "data-nudge-less" in page
    first = nudge.get_nudge(me_conn, nudge_id)["seen_at"]
    assert first and "data-nudge-notice" not in client.get("/apps").text
    me_conn.execute("UPDATE nudges SET seen_at=NULL")
    me_conn.commit()
    # what the page posts (assistant/chat/ui/nudges.tsx)
    for bad in (None, {}, {"ids": []}, {"ids": "1"}, {"ids": [True]}, {"ids": ["1"]}, {"ids": list(range(101))}):
        assert client.post("/api/nudges/seen", json=bad, headers=XLIFE).status_code == 400, bad
    assert nudge.get_nudge(me_conn, nudge_id)["seen_at"] is None
    assert client.post("/api/nudges/seen", json={"ids": [nudge_id, 999]}, headers=XLIFE).json() == {"ok": True}
    first = nudge.get_nudge(me_conn, nudge_id)["seen_at"]
    assert first and "data-nudge-notice" not in client.get("/apps").text
    assert has_tag(client.get("/chat").text, "div", data_nudge=nudge_id) and "data-unseen" not in client.get("/chat").text
    client.post("/api/nudges/seen", json={"ids": [nudge_id]}, headers=XLIFE)
    assert nudge.get_nudge(me_conn, nudge_id)["seen_at"] == first  # said again: nothing changes


def test_the_chat_says_what_was_seen_when_it_is_shown_and_when_it_is_redrawn():
    from pathlib import Path

    import life.assistant.chat as chat_pkg

    ui = Path(chat_pkg.__file__).parent / "ui"
    nudges = (ui / "nudges.tsx").read_text(encoding="utf-8")
    page = (ui / "chat.page.tsx").read_text(encoding="utf-8")
    assert "export function unseenIds(" in nudges and "!n.seen_at && !said.has(n.id)" in nudges
    # an effect on the page's data: when it is shown and each time it is drawn again with new data
    seen = page[page.index("const said = useRef("):]
    assert '"/api/nudges/seen"' in seen and "}, [data]);" in seen


def test_a_message_sent_before_the_two_kinds_went_still_draws_and_answers(client, me_conn):
    nudge_id = bundle(me_conn, OLD_CARE, OLD_BENEFIT, OLD_FINISH)
    assert f"/chat#nudge-{nudge_id}" in client.get("/apps").text  # the home's notice
    page = client.get("/chat").text
    for shown in ("이사 준비 14일째 기록이 없어요", "월세 세액공제", "'여행 준비' 거의 끝났어요",
                  'href="/apps/1" data-nudge-react="acted"', 'href="/items/5" data-nudge-react="acted"',
                  'data-say-now="여행 준비 마무리해 줘"'):
        assert shown in page, shown
    items = nudge.get_nudge(me_conn, nudge_id)["items"]
    for item, reaction in zip(items, ("dismissed", "liked", "acted")):
        r = client.post(f"/api/nudges/items/{item['id']}/react", json={"reaction": reaction}, headers=XLIFE)
        assert r.json() == {"ok": True, "reaction": reaction}
    assert "한 달 동안 이런 건 가져오지 않을게요" in client.get("/chat").text
    assert client.get("/settings").status_code == 200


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
    intro = repo.save(me_conn, day=config.today_local().isoformat(), kind="intro", intro="먼저 찾아와도 될까요?",
                        items=[])
    assert 'data-nudge-level="sometimes"' in client.get("/chat").text
    r = client.post("/api/prefs/nudge", json={"level": "sometimes", "nudge_id": intro}, headers=XLIFE)
    assert r.json()["level"] == "sometimes"
    assert nudge.get_nudge(me_conn, intro)["answered_at"]
    assert 'data-nudge-level="sometimes"' not in client.get("/chat").text
    page = client.get("/settings").text
    assert 'id="assistant"' in page and 'value="sometimes" checked' in page
    r = client.post("/api/prefs/nudge", json={"kinds": ["interest_news"]}, headers=XLIFE)
    assert r.json() == {"ok": True, "level": "sometimes", "kinds": ["interest_news"]}
    assert client.post("/api/prefs/nudge", json={"level": "loud"}, headers=XLIFE).status_code == 400
    assert client.post("/api/prefs/nudge", json={"kinds": ["spam"]}, headers=XLIFE).status_code == 400
    assert client.post("/api/prefs/nudge", json={}, headers=XLIFE).status_code == 400


def test_the_settings_offer_three_kinds_and_an_old_page_does_no_harm(client, me_conn):
    page = client.get("/settings").text
    for kind, label in (("app_idea", "새 앱 아이디어"), ("shared_app", "가족이 만든 앱"), ("interest_news", "관심 소식")):
        assert has_tag(page, "input", name="nudge_kind", value=kind, checked=True) and f"<span>{label}</span>" in page
    assert page.count('name="nudge_kind"') == 3
    assert 'value="benefit"' not in page and 'value="app_care"' not in page and "앱 챙기기" not in page
    # a page opened before the two kinds went still sends their boxes: they are dropped, not refused
    r = client.post("/api/prefs/nudge", json={"kinds": ["app_idea", "benefit", "app_care"]}, headers=XLIFE)
    assert r.status_code == 200 and r.json()["kinds"] == ["app_idea"]
    page = client.get("/settings").text
    assert has_tag(page, "input", name="nudge_kind", value="app_idea", checked=True)
    assert has_tag(page, "input", name="nudge_kind", value="shared_app") and not has_tag(page, "input", value="shared_app", checked=True)
