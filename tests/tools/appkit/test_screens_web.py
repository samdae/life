"""Apps with their own screen: app mode, the sandboxed frame, the bridge API, previews and
questions in the chat (web)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from life.tools.appkit.screen import FRAME_CSP
from life.tools.appkit.spec import validate_spec
from life.core.db import conn as db_conn
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo

from tests.support.web import has_tag, XLIFE

SCREEN = '<main id="a"></main><script>life.list("tasks").then(r => { a.textContent = r.length; });</script>'


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def wedding() -> dict:
    return validate_spec({
        "name": "결혼 준비", "icon": "💍", "description": "일정과 할 일", "color": "pink",
        "collections": [
            {"key": "info", "label": "기본 정보", "single": True, "fields": [
                f("wedding_day", "결혼식 날", "date"), f("place", "장소", "text")]},
            {"key": "tasks", "label": "할 일", "single": False, "fields": [
                f("title", "할 일", "text", required=True), f("due", "언제까지", "date"),
                f("status", "상태", "choice", options=["예정", "완료"])]},
        ],
        "links": [],
    })


@pytest.fixture
def app_id(me_conn):
    return app_repo.create_app(me_conn, wedding(), SCREEN)


def finish(me_conn, message, reply):
    turn_id = chat_repo.create_chat_turn(me_conn, message)
    chat_repo.claim_next_chat_turn(me_conn)
    chat_repo.finish_chat_turn(me_conn, turn_id, reply=reply)
    return turn_id


def reply(**over):
    r = {"reply": "만들어 볼게요.", "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
         "build": None, "build_error": None, "build_questions": None}
    r.update(over)
    return r


def build(**over):
    b = {"app_id": None, "spec": wedding(), "summary": ["할 일 (여러 건): 할 일(글, 필수)"],
         "seed": [{"collection": "tasks", "values": {"title": "상견례", "status": "예정"}}],
         "screen": SCREEN, "screen_error": None, "dropped": []}
    b.update(over)
    return b


# --- app mode -------------------------------------------------------------------------------------


def test_an_app_with_a_screen_opens_full_screen_in_a_sandboxed_frame(client, app_id):
    page = client.get(f"/apps/{app_id}").text
    assert f'src="/apps/{app_id}/frame"' in page and 'sandbox="allow-scripts allow-forms"' in page
    assert "allow-same-origin" not in page
    assert 'class="app-mode"' in page and 'class="tabbar"' not in page  # life's tab bar steps aside
    assert "appbar accent-pink" in page and "💍" in page and "결혼 준비" in page
    assert f'href="/apps/{app_id}?view=basic"' in page and "채팅으로 고치기" in page
    assert "/static/appframe.js" in page
    basic = client.get(f"/apps/{app_id}", params={"view": "basic"}).text
    assert "data-app-frame" not in basic and "기본 화면이에요" in basic and f'href="/apps/{app_id}">앱 화면으로' in basic


def test_the_frame_serves_the_screen_under_its_own_policy(client, app_id):
    r = client.get(f"/apps/{app_id}/frame")
    assert r.status_code == 200 and r.headers["content-security-policy"] == FRAME_CSP
    # no-transform keeps Cloudflare from adding its bot-detection script, which fails in the sandbox
    assert r.headers["cache-control"] == "no-store, no-transform"
    assert SCREEN in r.text and "window.life = Object.freeze" in r.text and '"preview": false' in r.text
    assert client.get("/apps/999/frame").status_code == 404
    # pages keep life's own policy
    assert client.get(f"/apps/{app_id}").headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"


def test_the_frame_takes_the_theme_chosen_in_settings(client, app_id):
    assert '<html lang="ko">' in client.get(f"/apps/{app_id}/frame").text
    assert client.post("/api/prefs/theme", json={"value": "dark"}, headers=XLIFE).status_code == 200
    assert '<html lang="ko" data-theme="dark">' in client.get(f"/apps/{app_id}/frame").text


def test_an_app_without_a_screen_shows_the_basic_screen_and_offers_one(client, me_conn):
    plain = app_repo.create_app(me_conn, wedding())
    page = client.get(f"/apps/{plain}").text
    assert "data-app-frame" not in page and "앱 화면 만들기" in page
    assert "%EA%B2%B0%ED%98%BC%20%EC%A4%80%EB%B9%84%20%EC%95%B1%20%ED%99%94%EB%A9%B4%20%EB%A7%8C%EB%93%A4%EC%96%B4%EC%A4%98" in page
    assert client.get(f"/apps/{plain}/frame").status_code == 404
    # one form per collection; the single one edits its one record
    assert 'data-collection="info"' in page and "data-single" in page and 'data-collection="tasks"' in page


def test_the_home_icon_carries_the_app_colour(client, app_id):
    assert f'class="app-icon accent-pink" href="/apps/{app_id}"' in client.get("/apps").text


# --- a page that is refreshed in place: the shell keeps what did not change ---------------------------


def test_the_frame_has_a_version_that_follows_its_screen_alone(client, me_conn, app_id):
    """The refreshed page keeps the frame while its data-version stays the same, and loads it again when
    another screen is behind the same address (static/appframe.js)."""
    def version() -> str:
        page = client.get(f"/apps/{app_id}").text
        return re.search(r'data-app-frame data-app-id="\d+" data-version="([0-9a-f]{12})"', page).group(1)

    first = version()
    assert client.post(f"/api/apps/{app_id}/remind", json={"on": False}, headers=XLIFE).status_code == 200
    app_repo.add_record(me_conn, app_id, {"title": "상견례"}, "tasks")
    assert version() == first  # nothing the screen is made of has changed
    app_repo.update_app(me_conn, app_id, wedding(), SCREEN.replace("a.textContent", "a.innerText"))
    assert version() != first
    assert client.post(f"/api/apps/{app_id}/undo", headers=XLIFE).status_code == 200
    assert version() == first  # the screen before is back


def test_rows_that_come_and_go_carry_a_key(client, me_conn, app_id):
    first = app_repo.add_record(me_conn, app_id, {"title": "상견례"}, "tasks")
    second = app_repo.add_record(me_conn, app_id, {"title": "청첩장"}, "tasks")
    basic = client.get(f"/apps/{app_id}", params={"view": "basic"}).text
    assert f'class="rec-row" data-key="{first}"' in basic and f'class="rec-row" data-key="{second}"' in basic
    app_repo.set_app_status(me_conn, app_id, "archived")
    assert f'<li class="list-row" data-key="{app_id}"><a href="/apps/{app_id}">' in client.get("/settings").text
    assert client.post(f"/api/apps/{app_id}/delete", headers=XLIFE).status_code == 200
    assert f'<li class="list-row" data-key="{app_id}" data-app-panel' in client.get("/settings").text


def test_the_page_scripts_keep_the_page_rules():
    """Nothing reloads the document or works at load, and every part can be refreshed in place: one part
    without update makes the shell draw its whole page anew (and an app's frame load again)."""
    static = Path(__file__).parents[3] / "src/life/tools/appkit/static"
    for name in ("apps.js", "appframe.js"):  # 지운 앱 of 설정 is React (ui/apps.section.tsx)
        source = (static / name).read_text(encoding="utf-8")
        for word in ("location.reload", "location.assign", "location.href", "DOMContentLoaded"):
            assert word not in source, (name, word)
        parts = re.split(r'^\s*Life\.page\("\w+", \{', source, flags=re.M)[1:]  # each part, to the next one
        # appframe.js is LifeFrame now, which the pages call (the chat's previews are React: ui/frames.tsx)
        assert (parts or name == "appframe.js") and all("update:" in part for part in parts), name
        assert ("addEventListener(\"message\"" in source) == ("removeEventListener(\"message\"" in source), name
    assert "document.addEventListener" not in (static / "apps.js").read_text(encoding="utf-8")


# --- the bridge API ---------------------------------------------------------------------------------


def test_records_by_collection_add_merge_and_delete(client, me_conn, app_id):
    base = f"/api/apps/{app_id}"
    r = client.post(f"{base}/records", json={"collection": "tasks", "values": {"title": "촬영", "status": "예정"}},
                    headers=XLIFE)
    rec = r.json()["record"]
    assert rec["collection"] == "tasks" and rec["values"] == {"title": "촬영", "status": "예정"}
    bad = client.post(f"{base}/records", json={"collection": "tasks", "values": {"status": "완료"}}, headers=XLIFE)
    assert bad.status_code == 400 and "할 일" in bad.json()["error"]
    nope = client.post(f"{base}/records", json={"collection": "gifts", "values": {"title": "x"}}, headers=XLIFE)
    assert nope.status_code == 400 and "'gifts' 기록 묶음이 없어요" in nope.json()["error"]
    # merge: only the given fields change, null empties one
    r = client.post(f"{base}/records/{rec['id']}", json={"values": {"status": "완료", "due": "2026-12-13"},
                                                         "merge": True}, headers=XLIFE)
    assert r.json()["record"]["values"] == {"title": "촬영", "due": "2026-12-13", "status": "완료"}
    r = client.post(f"{base}/records/{rec['id']}", json={"values": {"due": None}, "merge": True}, headers=XLIFE)
    assert r.json()["record"]["values"] == {"title": "촬영", "status": "완료"}
    assert client.post(f"{base}/records/{rec['id']}", json={"values": {}, "merge": "yes"},
                       headers=XLIFE).status_code == 400
    listed = client.get(f"{base}/records", params={"collection": "tasks"}).json()["records"]
    assert [x["id"] for x in listed] == [rec["id"]]
    assert client.get(f"{base}/records", params={"collection": "info"}).json()["records"] == []
    assert client.get(f"{base}/records", params={"collection": "x"}).status_code == 400
    assert client.post(f"{base}/records/{rec['id']}/delete", headers=XLIFE).status_code == 200
    assert client.get(f"{base}/records", params={"collection": "tasks"}).json()["records"] == []


def test_a_single_collection_keeps_one_record(client, me_conn, app_id):
    base = f"/api/apps/{app_id}/single/info"
    assert client.get(base).json() == {"values": {}, "id": None}
    r = client.post(base, json={"values": {"wedding_day": "2027-05-15"}}, headers=XLIFE)
    assert r.json()["record"]["values"] == {"wedding_day": "2027-05-15"}
    client.post(base, json={"values": {"place": "강남", "wedding_day": None}}, headers=XLIFE)
    assert client.get(base).json()["values"] == {"place": "강남"}
    # an add to a single collection also lands in its one record
    client.post(f"/api/apps/{app_id}/records", json={"collection": "info", "values": {"wedding_day": "2027-06-12"}},
                headers=XLIFE)
    rows = app_repo.list_records(me_conn, app_id, "info")
    assert len(rows) == 1 and rows[0]["values"] == {"place": "강남", "wedding_day": "2027-06-12"}
    assert client.post(f"/api/apps/{app_id}/single/tasks", json={"values": {"title": "x"}},
                       headers=XLIFE).status_code == 400
    app_repo.set_app_status(me_conn, app_id, "archived")
    assert client.post(base, json={"values": {"place": "x"}}, headers=XLIFE).status_code == 404
    assert client.get(base).status_code == 200  # reading an archived app is fine


def test_writes_need_the_x_life_header(client, app_id):
    r = client.post(f"/api/apps/{app_id}/records", json={"collection": "tasks", "values": {"title": "x"}})
    assert r.status_code == 403


# --- the chat: preview and questions -----------------------------------------------------------------------


def test_a_proposed_app_is_previewed_live_and_made(client, me_conn):
    turn_id = finish(me_conn, "결혼 준비 앱 만들어 줘", reply(build=build()))
    page = client.get("/chat").text
    assert f'src="/chat/{turn_id}/frame"' in page and "data-preview-frame" in page
    assert 'data-collections="info,tasks"' in page
    data = json.loads(client.raw("/chat").text.split("data-page-data>")[1].split("</script>")[0])["data"]
    turn = next(t for t in data["turns"] if t["id"] == turn_id)
    assert turn["reply"]["build"]["seed"] == build()["seed"]  # the starter records the preview starts from
    assert "흔히 챙기는 항목 1건을 미리 채워 두기" in page and "이대로 만들기" in page
    frame = client.get(f"/chat/{turn_id}/frame")
    assert frame.headers["content-security-policy"] == FRAME_CSP and '"preview": true' in frame.text
    assert frame.headers["cache-control"] == "no-store, no-transform"
    # the preview checks values against the proposed spec without storing them
    ok = client.post(f"/api/chat/{turn_id}/check", json={"collection": "tasks", "values": {"title": " 촬영 "}},
                     headers=XLIFE)
    assert ok.json() == {"values": {"title": "촬영"}}
    bad = client.post(f"/api/chat/{turn_id}/check", json={"collection": "tasks", "values": {"status": "완료"}},
                      headers=XLIFE)
    assert bad.status_code == 400
    assert app_repo.list_apps(me_conn) == []
    r = client.post(f"/api/chat/{turn_id}/apply", json={"build": True, "seed": True}, headers=XLIFE)
    assert r.json()["seeded"] == 1
    app = app_repo.get_app(me_conn, r.json()["app_id"])
    assert app["screen_html"] == SCREEN
    assert "미리 채운 기록 1건" in client.get("/chat").text
    assert client.post(f"/api/chat/{turn_id}/apply", json={"build": True, "seed": "yes"},
                       headers=XLIFE).status_code == 400


def test_a_change_with_dropped_fields_says_so(client, me_conn, app_id):
    finish(me_conn, "결혼 준비 고쳐 줘", reply(build=build(app_id=app_id, seed=[], dropped=["할 일의 상태"])))
    page = client.get("/chat").text
    assert "이대로 고치기" in page and "빠지는 칸: 할 일의 상태" in page and "미리 채워 두기" not in page


def test_no_preview_frame_without_a_screen(client, me_conn):
    turn_id = finish(me_conn, "앱", reply(build=build(screen=None)))
    assert client.get(f"/chat/{turn_id}/frame").status_code == 404
    assert client.get("/chat/999/frame").status_code == 404
    assert client.post("/api/chat/999/check", json={"collection": "tasks", "values": {}},
                       headers=XLIFE).status_code == 404


def test_questions_come_as_choices_on_the_latest_turn_only(client, me_conn):
    questions = {"request": "결혼 준비 앱", "questions": [
        {"text": "무엇을 같이 챙길까요?", "kind": "multi", "options": ["일정·할 일", "예산·지출", "업체"]},
        {"text": "하나만 고르기", "kind": "single", "options": ["가", "나"]},
        {"text": "결혼식 날짜가 정해졌어요?", "kind": "text", "options": []}]}
    turn_id = finish(me_conn, "결혼 준비 앱 만들어 줘", reply(reply="몇 가지만 정하고 만들게요.", build_questions=questions))
    page = client.get("/chat").text
    assert "data-clarify" in page and 'data-request="결혼 준비 앱"' in page
    assert has_tag(page, "input", type="checkbox", name=f"q{turn_id}-0", value="예산·지출")
    assert has_tag(page, "input", type="radio", name=f"q{turn_id}-1", value="가")
    assert "data-q-text" in page and "여러 개 골라도 돼요" in page and "그만 묻고 기획하기" in page
    finish(me_conn, "다른 얘기", reply(reply="네."))
    assert "data-clarify" not in client.get("/chat").text  # answered or passed over: not asked again


def test_a_running_turn_shows_what_it_is_doing(client, me_conn):
    turn_id = chat_repo.create_chat_turn(me_conn, "결혼 준비 앱 만들어 줘")
    chat_repo.claim_next_chat_turn(me_conn)
    chat_repo.set_chat_progress(me_conn, turn_id, "앱 화면을 짜는 중이에요.")
    assert "앱 화면을 짜는 중이에요." in client.get("/chat").text
    assert client.get(f"/api/chat/{turn_id}").json()["progress"] == "앱 화면을 짜는 중이에요."


# --- data from before collections ---------------------------------------------------------------------


def test_a_version_3_app_keeps_its_records_as_its_main_collection(life_home):
    import life.core.config as config

    path = config.me_db_path()
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(str(config.member_db_path(db_conn.OWNER_ID)) + suffix).unlink(missing_ok=True)
    v3 = sqlite3.connect(str(path))  # a version 3 database with one app
    v3.executescript((Path(db_conn.__file__).parent / "schema_me.sql").read_text(encoding="utf-8"))
    v3.execute("PRAGMA user_version=1")
    v3.executescript(db_conn._ME_2)
    v3.execute("PRAGMA user_version=2")
    v3.executescript(db_conn._ME_3)
    v3.execute("INSERT INTO apps (name, icon, spec_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
               ("결혼 준비 스케줄", "💍",
                '{"name": "결혼 준비 스케줄", "icon": "💍", "description": "", "fields": [{"key": "event_date", '
                '"label": "일정 날짜", "type": "date", "required": true, "options": [], "unit": ""}], '
                '"views": [{"type": "list", "title": "일정 목록", "field": "event_date", "op": null, '
                '"period": null, "group_by": null}], "links": []}', "t", "t"))
    v3.execute("INSERT INTO app_records (app_id, values_json, created_at, updated_at) VALUES "
               "(1, '{\"event_date\": \"2026-12-13\"}', 't', 't')")
    v3.commit()
    v3.close()
    c = db_conn.connect_me()
    try:
        assert c.execute("PRAGMA family.user_version").fetchone()[0] == 12
        app = app_repo.get_app(c, 1)
        assert app["screen_html"] is None and app["spec"]["collections"][0]["key"] == "main"
        assert app_repo.list_records(c, 1, "main")[0]["values"] == {"event_date": "2026-12-13"}
    finally:
        c.close()
