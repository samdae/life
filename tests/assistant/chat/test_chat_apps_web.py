"""The chat home, the app drawer and apps, the wallet, grades on the briefing (web)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from life.tools.appkit.spec import validate_spec
from life.core.config import today_local
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo

from tests.support.web import has_tag, XLIFE, make_entry


def ledger() -> dict:
    return validate_spec({
        "name": "가계부", "icon": "💰", "description": "쓴 돈 적기",
        "fields": [
            {"key": "day", "label": "날짜", "type": "date", "options": [], "required": True, "unit": ""},
            {"key": "amount", "label": "금액", "type": "money", "options": [], "required": True, "unit": ""},
            {"key": "category", "label": "분류", "type": "choice", "options": ["식비", "병원비"],
             "required": False, "unit": ""},
        ],
        "views": [
            {"type": "list", "title": "기록", "field": "day", "op": None, "period": None, "group_by": None},
            {"type": "summary", "title": "올해 합계", "field": "amount", "op": "sum", "period": "year",
             "group_by": "category"},
        ],
        "links": [{"profile_field": "medical_expenses", "field": "amount", "where_field": "category",
                   "where_value": "병원비"}],
    })


@pytest.fixture
def app_id(me_conn):
    return app_repo.create_app(me_conn, ledger())


def finish(me_conn, message, reply):
    turn_id = chat_repo.create_chat_turn(me_conn, message)
    assert chat_repo.claim_next_chat_turn(me_conn)["id"] == turn_id
    chat_repo.finish_chat_turn(me_conn, turn_id, reply=reply)
    return turn_id


def reply(**over):
    r = {"reply": "알겠어요.", "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
         "build": None, "build_error": None}
    r.update(over)
    return r


# --- chat ----------------------------------------------------------------------------------------


def test_the_chat_has_its_own_screen(client):
    page = client.get("/chat")
    assert page.status_code == 200
    assert "data-chat-form" in page.text and "내 상황 말하기" in page.text
    assert 'data-page="chat"' in page.text  # a React page (assistant/chat/ui/chat.page.tsx)
    assert 'class="chat-mode"' in page.text and 'class="tabbar"' not in page.text  # its own header
    assert "오늘 · 할 일 0 · 혜택 0" in page.text and 'aria-label="보내기"' in page.text
    said = client.get("/chat", params={"say": "가계부 앱 고쳐줘: "})
    assert "가계부 앱 고쳐줘: </textarea>" in said.text
    moved = client.get("/", params={"say": "가계부 앱 고쳐줘: "}, follow_redirects=False)
    assert moved.status_code == 303 and moved.headers["location"].startswith("/chat?say=")


def test_the_first_screen_is_the_home_unless_the_briefing_is_chosen(client, me_conn):
    assert 'class="app-grid"' in client.get("/").text
    assert 'value="apps" checked' in client.get("/settings").text
    assert client.post("/api/prefs/home", json={"value": "chat"}, headers=XLIFE).status_code == 400
    assert client.post("/api/prefs/home", json={"value": "briefing"}).status_code == 403  # no X-Life
    r = client.post("/api/prefs/home", json={"value": "briefing"}, headers=XLIFE)
    assert r.json() == {"ok": True, "value": "briefing"}
    page = client.get("/").text
    assert 'id="h-benefits"' in page and 'class="app-grid"' not in page
    assert 'value="briefing" checked' in client.get("/settings").text
    assert 'class="app-grid"' in client.get("/apps").text  # the home is still there


def test_the_theme_follows_the_phone_until_one_is_chosen(client):
    page = client.get("/briefing").text
    assert '<html lang="ko" data-nav="tab" data-tab-index="1">' in page  # no data-theme: the phone decides
    assert '<meta name="color-scheme" content="light dark">' in page
    assert page.count('name="theme-color"') == 2  # one per phone theme, the colour of the page's top edge
    assert has_tag(client.get("/settings").text, "input", name="theme", value="system", checked=True)
    assert client.post("/api/prefs/theme", json={"value": "blue"}, headers=XLIFE).status_code == 400
    assert client.post("/api/prefs/theme", json={"value": "dark"}).status_code == 403  # no X-Life
    r = client.post("/api/prefs/theme", json={"value": "dark"}, headers=XLIFE)
    assert r.json() == {"ok": True, "value": "dark"}
    page = client.get("/briefing").text
    assert '<html lang="ko" data-theme="dark" data-nav="tab"' in page and '<meta name="color-scheme" content="dark">' in page
    assert '<meta name="theme-color" content="#17141f">' in page and page.count('name="theme-color"') == 1
    assert has_tag(client.get("/settings").text, "input", name="theme", value="dark", checked=True)


def test_pages_load_the_component_kit_before_their_own_files(client):
    page = client.get("/briefing").text
    assert page.index("/static/life-ui.css") < page.index("/static/style.css")
    assert page.index("/static/life-ui.js") < page.index("/static/app.js")
    assert 'id="toast"' not in page  # LifeUI.toast draws its own


def test_the_ui_gallery_shows_every_part(client):
    assert 'href="/settings/ui"' in client.get("/settings").text
    page = client.get("/settings/ui").text
    for part in ("btn-primary", "badge-ok", "class=\"drow\"", "dchip due-late", "class=\"stat-tiles\"",
                 'type="date"', 'type="time"', "<select", 'class="switch"', 'type="range"', "data-stepper",
                 "class=\"subtabs\"", "skeleton", "accordion", 'data-demo="sheet"', 'data-demo="confirm"',
                 'data-demo="toast-action"', 'data-demo="month"', "accent-pink tinted"):
        assert part in page, part
    assert "/static/gallery.js" in page and 'class="tab is-active" aria-current="page"' in page


def test_chat_api_queues_a_turn(client, me_conn):
    assert client.post("/api/chat", json={"message": "  "}, headers=XLIFE).status_code == 400
    assert client.post("/api/chat", json={"message": "x" * 2001}, headers=XLIFE).status_code == 400
    assert client.post("/api/chat", json={"message": "안녕"}).status_code == 403  # no X-Life header
    r = client.post("/api/chat", json={"message": "안녕"}, headers=XLIFE)
    assert r.status_code == 200
    turn = client.get(f"/api/chat/{r.json()['id']}").json()
    assert turn["message"] == "안녕" and turn["status"] == "queued"
    assert "생각하는 중이에요" in client.get("/chat").text
    assert client.get("/api/chat/999").status_code == 404


def test_a_proposal_is_shown_and_applied(client, me_conn):
    turn_id = finish(me_conn, "경기도 고양에 살아", reply(
        values=[{"field": "region_sido", "label": "사는 곳(시·도)", "value": "경기도", "display": "경기도",
                 "current": None, "quote": "경기도 고양에 살아"}],
        open={"url": "/profile", "label": "프로필"}))
    page = client.get("/chat").text
    assert "data-apply" in page and "“경기도 고양에 살아”" in page and "프로필 열기" in page
    bad = client.post(f"/api/chat/{turn_id}/apply", json={"fields": "region_sido"}, headers=XLIFE)
    assert bad.status_code == 400
    r = client.post(f"/api/chat/{turn_id}/apply", json={"fields": ["region_sido"]}, headers=XLIFE)
    assert r.status_code == 200 and r.json()["saved"] == 1
    assert profile_repo.get_profile(me_conn)["region_sido"] == "경기도"
    assert "적용했어요: 프로필 1개" in client.get("/chat").text
    again = client.post(f"/api/chat/{turn_id}/apply", json={"fields": ["region_sido"]}, headers=XLIFE)
    assert again.status_code == 409
    assert client.post("/api/chat/999/apply", json={}, headers=XLIFE).status_code == 404


def test_applying_a_build_makes_the_app(client, me_conn):
    spec = ledger()
    turn_id = finish(me_conn, "가계부 만들어 줘", reply(
        build={"app_id": None, "spec": spec, "summary": ["기록 (여러 건): 날짜(날짜, 필수)"], "seed": [],
               "screen": None, "screen_error": "화면 코드를 받지 못했어요.", "dropped": []}))
    page = client.get("/chat").text
    assert "<strong>가계부</strong>" in page and "이대로 만들기" in page and "다시 말하기" in page
    assert "화면은 만들지 못했어요 (화면 코드를 받지 못했어요.)" in page and "data-preview-frame" not in page
    assert "고른 것만 적용돼요" not in page  # nothing to pick: the app is the one thing
    r = client.post(f"/api/chat/{turn_id}/apply", json={"build": True}, headers=XLIFE)
    new_id = r.json()["app_id"]
    assert app_repo.get_app(me_conn, new_id)["name"] == "가계부"
    assert f'<a href="/apps/{new_id}">가계부 열기</a>' in client.get("/chat").text


def test_a_build_error_and_a_failed_turn_are_shown(client, me_conn):
    finish(me_conn, "앱 만들어 줘", reply(build_error="칸은 1~15개여야 해요."))
    turn_id = chat_repo.create_chat_turn(me_conn, "또")
    chat_repo.claim_next_chat_turn(me_conn)
    chat_repo.finish_chat_turn(me_conn, turn_id, error="답을 만들지 못했어요: 한도")
    page = client.get("/chat").text
    assert "앱 설계도를 만들지 못했어요. 칸은 1~15개여야 해요." in page
    assert "답을 만들지 못했어요: 한도" in page


def test_a_message_can_skip_the_wait_and_a_waiting_one_says_so(client, me_conn):
    first = chat_repo.create_chat_turn(me_conn, "가계부 앱 만들어 줘")
    chat_repo.claim_next_chat_turn(me_conn)
    chat_repo.set_chat_progress(me_conn, first, "앱을 설계하는 중이에요.")
    assert client.post("/api/chat", json={"message": "또", "now": "yes"}, headers=XLIFE).status_code == 400
    after = client.post("/api/chat", json={"message": "병원비 칸도"}, headers=XLIFE).json()["id"]
    now = client.post("/api/chat", json={"message": "오늘 뭐 해?", "now": True}, headers=XLIFE).json()["id"]
    assert chat_repo.get_chat_turn(me_conn, after)["skip_wait"] is False
    assert chat_repo.get_chat_turn(me_conn, now)["skip_wait"] is True
    page = client.get("/chat").text
    assert page.count("앞 답이 끝나면 이어서 답할게요.") == 1  # the 'after' one only
    assert page.count("data-turn-stop") == 3
    assert 'data-build-progress="">' in page and "1. 설계" in page and "2. 코드·시험" in page and "3. 화면 짜기" in page
    stage = client.get(f"/api/chat/{first}").json()["stage"]
    assert stage["step"] == 0 and stage["steps"] == ["설계", "코드·시험", "화면 짜기"]
    assert client.get(f"/api/chat/{now}").json()["stage"] is None


def test_a_turn_can_be_stopped(client, me_conn):
    turn_id = client.post("/api/chat", json={"message": "안녕"}, headers=XLIFE).json()["id"]
    assert client.post(f"/api/chat/{turn_id}/stop").status_code == 403  # no X-Life header
    assert client.post(f"/api/chat/{turn_id}/stop", headers=XLIFE).json() == {"ok": True}
    assert client.post(f"/api/chat/{turn_id}/stop", headers=XLIFE).status_code == 409
    assert client.post("/api/chat/999/stop", headers=XLIFE).status_code == 404
    page = client.get("/chat").text
    assert "멈췄어요." in page and 'data-resend="안녕"' in page and "data-turn-wait" not in page


def test_a_proposed_app_can_be_discarded(client, me_conn):
    spec = ledger()
    turn_id = finish(me_conn, "가계부 만들어 줘", reply(
        build={"app_id": None, "spec": spec, "summary": ["기록"], "seed": [],
               "screen": "<main></main>", "screen_error": None, "dropped": []}))
    page = client.get("/chat").text
    assert "data-discard" in page and "만들기 취소" in page and f'id="turn-{turn_id}"' in page
    assert client.get(f"/chat/{turn_id}/frame").status_code == 200
    r = client.post(f"/api/chat/{turn_id}/discard", headers=XLIFE)
    assert r.json()["discarded"]["name"] == "가계부"
    page = client.get("/chat").text
    assert "💰 가계부 만들기를 취소했어요." in page and "data-apply" not in page
    assert client.get(f"/chat/{turn_id}/frame").status_code == 404
    assert client.post(f"/api/chat/{turn_id}/discard", headers=XLIFE).status_code == 409
    assert client.post("/api/chat/999/discard", headers=XLIFE).status_code == 404


# --- apps ------------------------------------------------------------------------------------------


def test_the_drawer_lists_active_apps(client, me_conn, app_id):
    page = client.get("/apps").text
    assert f'href="/apps/{app_id}"' in page and "가계부" in page
    app_repo.set_app_status(me_conn, app_id, "archived")
    page = client.get("/apps").text
    drawer = page[page.index('aria-label="앱"'):page.index("</nav>", page.index('aria-label="앱"'))]
    assert f'href="/apps/{app_id}"' not in drawer  # not in the drawer: under 지난 프로젝트
    assert 'id="past"' in page and f'href="/apps/{app_id}"' in page[page.index('id="past"'):]
    assert "가계부" in client.get("/settings").text  # archived apps are listed in settings


def test_records_add_update_delete(client, me_conn, app_id):
    page = client.get(f"/apps/{app_id}").text
    assert "data-record-form" in page and "아직 기록이 없어요" in page
    assert f'value="{today_local().isoformat()}"' in page  # the date starts at today
    bad = client.post(f"/api/apps/{app_id}/records", json={"values": {"day": "2026-12-01"}}, headers=XLIFE)
    assert bad.status_code == 400 and "금액" in bad.json()["error"]
    day = today_local().isoformat()
    r = client.post(f"/api/apps/{app_id}/records",
                    json={"values": {"day": day, "amount": "12,000", "category": "식비"}}, headers=XLIFE)
    rid = r.json()["id"]
    assert r.json()["record"]["values"] == {"day": day, "amount": 12000, "category": "식비"}
    page = client.get(f"/apps/{app_id}").text
    assert "12,000원" in page and "식비" in page and "기록 1건" in page
    edit = client.get(f"/apps/{app_id}", params={"edit": rid}).text
    assert "기록 고치기" in edit and 'value="12,000"' in edit and f'data-record-id="{rid}"' in edit
    r = client.post(f"/api/apps/{app_id}/records/{rid}",
                    json={"values": {"day": day, "amount": 9000, "category": "병원비"}}, headers=XLIFE)
    assert r.status_code == 200
    assert app_repo.get_record(me_conn, rid)["values"]["amount"] == 9000
    assert client.post(f"/api/apps/{app_id}/records/{rid}/delete", headers=XLIFE).status_code == 200
    assert app_repo.list_records(me_conn, app_id) == []
    assert client.post(f"/api/apps/{app_id}/records/{rid}/delete", headers=XLIFE).status_code == 404
    assert client.get("/apps/999").status_code == 404


def test_an_update_keeps_values_of_fields_the_spec_dropped(client, me_conn, app_id):
    rid = app_repo.add_record(me_conn, app_id, {"day": "2026-12-01", "amount": 1000, "old": "남은 값"})
    client.post(f"/api/apps/{app_id}/records/{rid}", json={"values": {"day": "2026-12-02", "amount": 2000}},
                headers=XLIFE)
    assert app_repo.get_record(me_conn, rid)["values"] == {"day": "2026-12-02", "amount": 2000, "old": "남은 값"}


def test_archive_restore_and_undo(client, me_conn, app_id):
    assert "바로 전으로 되돌리기" not in client.get(f"/apps/{app_id}").text
    assert client.post(f"/api/apps/{app_id}/undo", headers=XLIFE).status_code == 409
    changed = ledger()
    changed["name"] = "새 가계부"
    app_repo.update_app_spec(me_conn, app_id, changed)
    assert "바로 전으로 되돌리기" in client.get(f"/apps/{app_id}").text
    assert client.post(f"/api/apps/{app_id}/undo", headers=XLIFE).status_code == 200
    assert app_repo.get_app(me_conn, app_id)["name"] == "가계부"
    assert client.post(f"/api/apps/{app_id}/status", json={"status": "gone"}, headers=XLIFE).status_code == 400
    assert client.post(f"/api/apps/{app_id}/status", json={"status": "archived"}, headers=XLIFE).status_code == 200
    page = client.get(f"/apps/{app_id}").text
    assert "보관한 앱이에요" in page and "data-record-form" not in page
    r = client.post(f"/api/apps/{app_id}/records", json={"values": {"day": "2026-12-01", "amount": 1}},
                    headers=XLIFE)
    assert r.status_code == 404  # an archived app takes no records
    client.post(f"/api/apps/{app_id}/status", json={"status": "active"}, headers=XLIFE)
    assert "data-record-form" in client.get(f"/apps/{app_id}").text


def test_a_profile_link_is_offered_and_applied(client, me_conn, app_id):
    day = today_local().isoformat()
    app_repo.add_record(me_conn, app_id, {"day": day, "amount": 30000, "category": "병원비"})
    app_repo.add_record(me_conn, app_id, {"day": day, "amount": 5000, "category": "식비"})
    page = client.get(f"/apps/{app_id}").text
    assert "올해 &#39;병원비&#39; 금액 합계가 <strong>30,000원</strong>" in page and "data-app-link=\"0\"" in page
    assert client.post(f"/api/apps/{app_id}/links/3", headers=XLIFE).status_code == 404
    r = client.post(f"/api/apps/{app_id}/links/0", headers=XLIFE)
    assert r.status_code == 200 and r.json()["value"] == 30000
    assert profile_repo.get_profile(me_conn)["medical_expenses"] == 30000
    assert "data-app-link" not in client.get(f"/apps/{app_id}").text  # equal now: no offer


# --- grades, kinds, wallet ------------------------------------------------------------------------------


def tags(**over):
    t = {"pattern": "once", "how": "", "until": None, "until_text": "", "basis": "mine", "money": True,
         "health": "none", "kind": "support", "interest": False}
    t.update(over)
    return t


def test_grade_3_folds_into_reference_and_hiding_a_kind_moves_entries(client, me_conn, seeded):
    item_id = seeded["item_id"]
    today = today_local().isoformat()
    body = {"day": today, "generated_at": "2026-12-08T00:00:00Z", "notify_count": 1, "open_questions": 0,
            "sections": [
                {"id": "new", "title": "새로 해당되는 것", "entries": [
                    make_entry(item_id, title="월세액 세액공제", tags=tags(pattern="yearly")),
                    make_entry(301, title="청년 체험 프로그램", headline="체험 프로그램", tags=tags(kind="program"))]},
                {"id": "reference", "title": "참고", "entries": [
                    make_entry(302, title="누구나 쓰는 안내", headline="안내", tags=tags(basis="anyone", money=False))]},
            ]}
    benefit_repo.save_briefing(me_conn, day=today, kind="daily", title="오늘", body=body, entry_count=3,
                          notify_count=1)
    page = client.get("/benefits").text
    assert "section-reference" in page and "누구나 쓰는 안내" in page
    new_part = page.split("section-reference")[0]
    assert "청년 체험 프로그램" in new_part  # grade 2 stays
    assert client.post("/api/kinds/support", json={"hidden": True}, headers=XLIFE).status_code == 400
    r = client.post("/api/kinds/program", json={"hidden": True}, headers=XLIFE)
    assert r.json()["hidden"] == ["program"]
    page = client.get("/benefits").text
    assert "청년 체험 프로그램" not in page.split("section-reference")[0]
    assert "교육·체험" in client.get("/settings").text


def test_item_page_shows_chips_and_the_using_button(client, me_conn, seeded):
    item_id = seeded["item_id"]
    mid = benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="해당",
                             stage="llm", why="월세", deps={}, headline="월세 공제")
    benefit_repo.set_match_tags(me_conn, mid, tags(pattern="repeat", how="결제할 때 카드를 보여 줘요",
                                               until="2027-02-28", health="benefit"))
    page = client.get(f"/items/{item_id}").text
    assert "결제할 때 카드를 보여 줘요" in page
    assert "내 조건" in page and "건강" in page
    assert 'data-set-state="using"' in page


def test_using_state_and_the_wallet(client, me_conn, seeded):
    item_id = seeded["item_id"]
    assert "아직 없어요" in client.get("/wallet").text
    mid = benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="해당",
                             stage="llm", why="월세", deps={})
    benefit_repo.set_match_tags(me_conn, mid, tags(pattern="ongoing", until="2027-02-28"))
    bad = client.post(f"/api/items/{item_id}/state", json={"state": "using", "until": "내년"}, headers=XLIFE)
    assert bad.status_code == 400
    r = client.post(f"/api/items/{item_id}/state", json={"state": "using"}, headers=XLIFE)
    assert r.json()["until"] == "2027-02-28"  # from the tags when not given
    soon = (today_local() + timedelta(days=3)).isoformat()
    r = client.post(f"/api/items/{item_id}/state", json={"state": "using", "until": soon},
                    headers=XLIFE)
    assert r.json()["until"] == soon
    page = client.get("/wallet").text
    assert "월세액 세액공제" in page and "곧 끝나요" in page
    assert "내 혜택" in client.get("/benefits").text  # the wallet line in the benefits app
    hub = client.get("/briefing").text
    assert "쓰고 있는 혜택 중 살펴볼 것 1건" in hub
    today = hub[hub.index('id="today"'):hub.index("</section>", hub.index('id="today"'))]
    assert 'D-3</span>' in today and '<span class="drow-main">월세액 세액공제</span>' in today
    assert "정부 혜택 · 쓰는 기간 끝남" in today


def test_done_with_again_days(client, me_conn, seeded):
    item_id = seeded["item_id"]
    bad = client.post(f"/api/items/{item_id}/state", json={"state": "done", "again_days": 0}, headers=XLIFE)
    assert bad.status_code == 400
    r = client.post(f"/api/items/{item_id}/state", json={"state": "done", "again_days": 365}, headers=XLIFE)
    assert r.status_code == 200
    state = benefit_repo.get_item_states(me_conn)[item_id]
    assert state["state"] == "done" and state["until_day"] == (today_local() + timedelta(days=365)).isoformat()
