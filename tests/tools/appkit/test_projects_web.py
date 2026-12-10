"""Apps as projects (web): what is coming, progress, related benefits, reminders, records changed
and removed by chat, finishing, deleting (records kept), restoring and purging a project."""

from __future__ import annotations

from datetime import timedelta

import pytest

from life.tools.appkit.spec import validate_spec
from life.core.config import today_local
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo

from tests.support.web import XLIFE


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def wedding(name="결혼 준비", keywords=()) -> dict:
    return validate_spec({
        "name": name, "icon": "💍", "description": "일정과 할 일", "color": "pink", "keywords": list(keywords),
        "collections": [{"key": "tasks", "label": "할 일", "single": False, "fields": [
            f("title", "할 일", "text", required=True), f("due", "언제까지", "date"),
            f("status", "상태", "choice", options=["예정", "완료"])]}],
        "links": [],
    })


@pytest.fixture
def app_id(me_conn):
    return app_repo.create_app(me_conn, wedding())


def day(n: int) -> str:
    return (today_local() + timedelta(days=n)).isoformat()


def task(conn, app, title, due=None, status="예정"):
    values = {"title": title, "status": status}
    if due:
        values["due"] = due
    return app_repo.add_record(conn, app, values, "tasks")


def finish_turn(me_conn, message, reply):
    turn_id = chat_repo.create_chat_turn(me_conn, message)
    chat_repo.claim_next_chat_turn(me_conn)
    chat_repo.finish_chat_turn(me_conn, turn_id, reply=reply)
    return turn_id


def reply(**over):
    r = {"reply": "알겠어요.", "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
         "build": None, "build_error": None, "build_questions": None, "finish": None, "finish_error": None}
    r.update(over)
    return r


def section(page: str, sid: str) -> str:
    start = page.index(f'id="{sid}"')
    return page[start:page.index("</section>", start)]


# --- the master briefing and the drawer ------------------------------------------------------------


def row(part: str, chip: str, title: str) -> bool:
    """A dated row: its D-day chip, then its title."""
    at = part.find(f'{chip}</span>')
    return at >= 0 and part.find(f'<span class="drow-main">{title}</span>', at) - at < 120


def apps_part(page: str) -> str:
    return page[page.index('id="apps"'):page.index("</main>")]


def test_the_briefing_gathers_what_is_coming_in_every_app_and_a_part_per_app(client, me_conn, app_id):
    page = client.get("/briefing").text
    assert "가까운 날짜에 할 일이 없어요" in section(page, "today")
    assert "결혼 준비" in apps_part(page) and "기록 0건" in apps_part(page)
    task(me_conn, app_id, "드레스 투어", day(1))
    task(me_conn, app_id, "청첩장 시안", day(-2))
    task(me_conn, app_id, "예식장 계약", day(-5), "완료")
    task(me_conn, app_id, "본식 날짜 잡기", day(40))
    other = app_repo.create_app(me_conn, wedding("이사 준비"))
    task(me_conn, other, "짐 싸기", day(3))
    page = client.get("/briefing").text
    coming = section(page, "today")
    assert row(coming, "D-1", "드레스 투어") and "청첩장 시안" not in coming  # past days are not shown (12-10)
    assert row(coming, "D-3", "짐 싸기") and "💍 이사 준비" in coming  # every app in one list
    assert "예식장 계약" not in coming and "본식 날짜 잡기" not in coming
    assert coming.index("드레스 투어") < coming.index("짐 싸기")  # by date
    parts = apps_part(page)
    assert "완료 1/4" in parts and '<progress value="1" max="4">' in parts
    assert "다음: 드레스 투어 D-1" in parts and "이번 주 1건" in parts and "지난 일 1건" in parts
    assert parts.index("결혼 준비") < parts.index("이사 준비")
    benefits = section(page, "benefits")
    assert 'href="/benefits"' in benefits and "정부 혜택 열기" in benefits  # the built-in app's part
    assert page.index('id="today"') < page.index('id="benefits"') < page.index('id="apps"')
    app_repo.set_app_status(me_conn, other, "archived")
    assert "이사 준비" not in client.get("/briefing").text  # an archived app leaves the briefing


def test_the_briefing_shows_the_benefits_due_soon_and_the_top_entries(client, me_conn, seeded_briefing):
    page = client.get("/briefing").text
    coming = section(page, "today")
    assert "정부 혜택 · 신청 기한" in coming and f'href="/items/{seeded_briefing["item_id"]}"' in coming
    benefits = section(page, "benefits")
    assert "기한 가까움 <strong>1</strong>" in benefits and "답을 기다리는 질문이 2건" in benefits
    assert benefits.count('class="drow"') <= 3 and "월세 세액공제를 신청하세요" in benefits
    assert "건 더 <span" in benefits  # the rest is in the app


def test_the_home_puts_the_benefits_app_beside_the_owners_apps(client, me_conn, app_id, fill_profile):
    fill_profile(me_conn, region_sido="경기도")
    page = client.get("/apps").text
    grid = page[page.index('aria-label="앱"'):page.index("</nav>", page.index('aria-label="앱"'))]
    assert grid.index('href="/benefits"') < grid.index(f'href="/apps/{app_id}"') < grid.index("새 앱 만들기")
    for gone in ('href="/wallet"', 'href="/questions"', 'href="/profile"', 'id="upcoming"', 'id="projects"'):
        assert gone not in page, gone
    assert 'id="today"' in page and 'class="widgets"' in page  # what is coming, then the widgets
    benefit_repo.open_question(me_conn, text="전입신고를 했나요?")
    page = client.get("/apps").text
    assert 'aria-label="질문 1개">1</span>' in page and "질문 1개 기다림" in page


def test_the_benefits_app_has_its_own_bar_and_tabs(client, me_conn, seeded):
    for path, current in (("/benefits", "혜택"), ("/wallet", "내 혜택"), ("/questions", "질문"),
                          ("/ask", "물어보기"), ("/filtered", "걸러낸 것")):
        page = client.get(path).text
        assert 'class="app-mode"' in page and 'class="tabbar"' not in page, path  # an app, full screen
        assert "🏛️</span>정부 혜택" in page and 'href="/apps" aria-label="홈으로"' in page, path
        assert 'class="stat-tiles"' in page and 'class="sheet"' in page, path
        assert f'aria-current="page">{current}' in page, path
    page = client.get(f"/items/{seeded['item_id']}").text
    assert 'href="/benefits" aria-label="혜택 목록으로"' in page and 'aria-current="page"' not in page.split("</nav>")[0]
    assert 'class="stat-tiles"' not in page  # an item page skips the numbers
    benefit_repo.open_question(me_conn, text="전입신고를 했나요?")
    assert '질문 <span class="count">1</span>' in client.get("/wallet").text


def test_the_profile_belongs_to_the_master(client):
    page = client.get("/profile").text
    assert 'href="/settings" class="tab is-active"' in page
    assert 'href="/profile"' in client.get("/settings").text


def test_finished_projects_are_listed_with_their_summary_title(client, me_conn, app_id):
    other = app_repo.create_app(me_conn, wedding("이사 준비"))
    app_repo.set_app_status(me_conn, other, "archived")
    app_repo.finish_app(me_conn, app_id, {"title": "2027년 5월 결혼", "summary": "잘 끝냈어요.", "highlights": [],
                                         "facts": [["할 일", "3건"]], "written_on": "2026-12-08"})
    past = section(client.get("/apps").text, "past")
    assert "결혼 준비" in past and "마무리 · 2027년 5월 결혼" in past
    assert "이사 준비" in past and "보관함" in past
    page = client.get(f"/apps/{app_id}").text
    assert "2027년 5월 결혼" in page and "에 마무리했어요." in page and "잘 끝냈어요." in page
    assert "마무리한 앱이에요" in page and "되살리기" in page


# --- related benefits ------------------------------------------------------------------------------------


def test_related_benefits_are_the_judged_ones_that_share_the_apps_words(client, me_conn, seeded):
    moving = app_repo.create_app(me_conn, wedding("이사 준비", keywords=["월세", "전입신고"]))
    wedding_id = app_repo.create_app(me_conn, wedding())
    page = client.get(f"/apps/{moving}/benefits").text
    assert "아직 없어요" in page and "먼저 채팅에서 내 상황을 말해 주면" in page
    assert "찾은 말: 월세, 전입신고" in page
    benefit_repo.save_match(me_conn, item_id=seeded["item_id"], item_version=2, profile_hash="h", verdict="해당",
                       stage="llm", why="월세로 살아요", headline="월세 세액공제를 신청하세요")
    page = client.get(f"/apps/{moving}/benefits").text
    assert "월세액 세액공제" in page and "월세 세액공제를 신청하세요" in page and "아직 없어요" not in page
    assert "관련 혜택 1건" in client.get(f"/apps/{moving}").text
    assert "월세액 세액공제" not in client.get(f"/apps/{wedding_id}/benefits").text  # other words
    assert "관련 혜택 1건" not in client.get(f"/apps/{wedding_id}").text
    benefit_repo.set_item_state(me_conn, seeded["item_id"], "ignored")
    assert "월세액 세액공제" not in client.get(f"/apps/{moving}/benefits").text
    assert client.get("/apps/999/benefits").status_code == 404


# --- reminders and deleting -------------------------------------------------------------------------------


def test_date_reminders_can_be_turned_off_per_app(client, me_conn, app_id):
    page = client.get(f"/apps/{app_id}").text
    assert 'data-app-remind="false"' in page and "날짜 알림 끄기" in page
    assert "마무리하기 (정리하고 보관)" in page and "%EB%A7%88%EB%AC%B4%EB%A6%AC%ED%95%B4%EC%A4%98" in page
    assert client.post(f"/api/apps/{app_id}/remind", json={"on": "no"}, headers=XLIFE).status_code == 400
    assert client.post(f"/api/apps/{app_id}/remind", json={"on": False}).status_code == 403  # no X-Life
    r = client.post(f"/api/apps/{app_id}/remind", json={"on": False}, headers=XLIFE)
    assert r.json() == {"ok": True, "remind": False}
    assert app_repo.get_app(me_conn, app_id)["remind"] is False
    assert "날짜 알림 켜기" in client.get(f"/apps/{app_id}").text
    app_repo.set_app_status(me_conn, app_id, "archived")
    assert client.post(f"/api/apps/{app_id}/remind", json={"on": True}, headers=XLIFE).status_code == 404


def test_a_lookup_reply_says_how_far_it_searched(client, me_conn):
    finish_turn(me_conn, "작년 스드메 얼마였지?", reply(
        reply="스드메로 320만 원 썼어요.",
        lookup={"found": True, "matched": 3, "scanned": 1234, "apps": ["결혼 준비"], "wide": True, "calls": 1}))
    finish_turn(me_conn, "고마워", reply(reply="네."))
    page = client.get("/chat").text
    assert "앱 기록 1,234건을 찾아봤어요 · 맞는 기록 3건 (결혼 준비)" in page
    assert page.count("data-lookup-note") == 1


def test_a_deleted_app_keeps_its_records_until_it_is_purged_by_name(client, me_conn, app_id):
    task(me_conn, app_id, "드레스 투어")
    task(me_conn, app_id, "청첩장")
    assert "danger-zone" not in client.get(f"/apps/{app_id}").text
    r = client.post(f"/api/apps/{app_id}/delete", headers=XLIFE)
    assert r.status_code == 409 and "보관한 앱만" in r.json()["error"]
    app_repo.set_app_status(me_conn, app_id, "archived")
    page = client.get(f"/apps/{app_id}").text
    assert "danger-zone" in page and "앱 지우기" in page and "기록 2건은 남아서" in page
    assert client.post(f"/api/apps/{app_id}/delete").status_code == 403  # no X-Life header
    assert client.post(f"/api/apps/{app_id}/delete", headers=XLIFE).json() == {"ok": True, "kept": 2}

    # gone from every list and page, but the records stay (the chat's lookups read them)
    assert app_repo.get_app(me_conn, app_id) is None and len(app_repo.list_records(me_conn, app_id)) == 2
    assert app_repo.list_apps(me_conn, status="archived") == []
    assert [a["id"] for a in app_repo.list_apps(me_conn, status=None, deleted=True)] == [app_id]
    assert client.get(f"/apps/{app_id}").status_code == 404
    assert f'href="/apps/{app_id}"' not in client.get("/apps").text
    assert client.post(f"/api/apps/{app_id}/delete", headers=XLIFE).status_code == 404
    settings = client.get("/settings").text
    assert "지운 앱" in settings and "기록 2건" in settings and 'data-app-purge' in settings

    # back to the archive, then deleted again and purged by its name
    assert client.post(f"/api/apps/{app_id}/restore", headers=XLIFE).json() == {"ok": True}
    assert app_repo.get_app(me_conn, app_id)["status"] == "archived"
    assert client.post(f"/api/apps/{app_id}/purge", json={"name": "결혼 준비"}, headers=XLIFE).status_code == 404
    client.post(f"/api/apps/{app_id}/delete", headers=XLIFE)
    assert client.post(f"/api/apps/{app_id}/purge", json={"name": "결혼"}, headers=XLIFE).status_code == 400
    r = client.post(f"/api/apps/{app_id}/purge", json={"name": " 결혼 준비 "}, headers=XLIFE)
    assert r.json() == {"ok": True, "removed": 2}
    assert app_repo.get_app(me_conn, app_id, deleted=None) is None and app_repo.list_records(me_conn, app_id) == []
    assert "지운 앱" not in client.get("/settings").text


# --- the chat: change, remove, finish -----------------------------------------------------------------------


def test_chat_cards_change_and_remove_records_and_finish_the_project(client, me_conn, app_id):
    dress = task(me_conn, app_id, "드레스 투어", day(4))
    studio = task(me_conn, app_id, "스튜디오 촬영", day(9))
    common = {"app_id": app_id, "app_name": "결혼 준비", "collection": "tasks", "collection_label": "할 일"}
    turn_id = finish_turn(me_conn, "드레스 투어 끝났고 스튜디오는 취소야. 마무리해줘", reply(
        records=[
            {**common, "action": "change", "record_id": dress, "title": "드레스 투어", "values": {"status": "완료"},
             "display": [["상태", "예정", "완료"]], "quote": "드레스 투어 끝났고"},
            {**common, "action": "remove", "record_id": studio, "title": "스튜디오 촬영", "values": {},
             "display": [["할 일", "스튜디오 촬영"]], "quote": "스튜디오는 취소야"},
        ],
        finish={"app_id": app_id, "app_name": "결혼 준비", "icon": "💍", "color": "pink",
                "title": "2027년 결혼 준비", "summary": "차근차근 끝냈어요.", "highlights": ["드레스 골랐음"],
                "facts": [["할 일", "2건 (완료 1건)"]], "written_on": today_local().isoformat()}))
    page = client.get("/chat").text
    assert "할 일 기록 고치기</strong> 드레스 투어" in page and "상태 예정 → 완료" in page
    assert "할 일 기록 지우기</strong> 스튜디오 촬영" in page
    assert "2027년 결혼 준비" in page and 'data-kind="finish"' in page and "이 정리를 남기고 앱을 보관하기" in page
    assert ">적용</button>" in page
    r = client.post(f"/api/chat/{turn_id}/apply", json={"records": [0, 1], "finish": "yes"}, headers=XLIFE)
    assert r.status_code == 400
    r = client.post(f"/api/chat/{turn_id}/apply", json={"records": [0, 1], "finish": True}, headers=XLIFE)
    out = r.json()
    assert out["changed"] == 1 and out["removed"] == 1 and out["finished"] == app_id
    assert app_repo.get_record(me_conn, dress)["values"]["status"] == "완료"
    assert app_repo.get_record(me_conn, studio) is None
    app = app_repo.get_app(me_conn, app_id)
    assert app["status"] == "archived" and app["summary"]["title"] == "2027년 결혼 준비"
    page = client.get("/chat").text
    assert "기록 고침 1건" in page and "기록 지움 1건" in page
    assert f'<a href="/apps/{app_id}">결혼 준비</a> 마무리' in page


def test_a_finish_alone_asks_to_finish_and_can_be_left_out(client, me_conn, app_id):
    turn_id = finish_turn(me_conn, "결혼 준비 마무리해줘", reply(finish={
        "app_id": app_id, "app_name": "결혼 준비", "icon": "💍", "color": "pink", "title": "정리",
        "summary": "", "highlights": [], "facts": [], "written_on": today_local().isoformat()}))
    page = client.get("/chat").text
    assert "이대로 마무리하기" in page and "고른 것만 적용돼요" not in page
    out = client.post(f"/api/chat/{turn_id}/apply", json={"finish": False}, headers=XLIFE).json()
    assert out["finished"] is None and app_repo.get_app(me_conn, app_id)["status"] == "active"
    assert "고른 것이 없었어요" in client.get("/chat").text


def test_profile_values_from_a_finish_are_marked_and_applied_when_ticked(client, me_conn, app_id):
    profile_repo.set_profile_values(me_conn, {"marital_status": "미혼"})
    turn_id = finish_turn(me_conn, "결혼 준비 마무리해줘", reply(
        values=[{"field": "marital_status", "label": "혼인 상태", "value": "기혼", "display": "기혼",
                 "current": "미혼", "quote": '"title": "본식"', "source": "finish"}],
        finish={"app_id": app_id, "app_name": "결혼 준비", "icon": "💍", "color": "pink", "title": "정리",
                "summary": "", "highlights": [], "facts": [], "written_on": today_local().isoformat()}))
    page = client.get("/chat").text
    assert '<span class="badge">마무리</span> <strong>혼인 상태</strong>: 기혼' in page and "(지금: 미혼)" in page
    assert "다시 판정할 항목으로 잡혀요" in page and ">적용</button>" in page
    out = client.post(f"/api/chat/{turn_id}/apply", json={"fields": ["marital_status"], "finish": True},
                      headers=XLIFE).json()
    assert out["saved"] == 1 and out["finished"] == app_id
    assert profile_repo.get_profile(me_conn)["marital_status"] == "기혼"


def test_a_failed_finish_is_said_in_the_chat(client, me_conn):
    finish_turn(me_conn, "없는 앱 마무리해줘", reply(finish_error="마무리할 앱을 찾지 못했어요."))
    page = client.get("/chat").text
    assert "마무리할 앱을 찾지 못했어요." in page and "data-apply" not in page


def test_a_coming_row_marked_seen_stays_hidden_until_its_date_changes(client, me_conn, app_id):
    task(me_conn, app_id, "드레스 투어", day(1))
    rid = app_repo.list_records(me_conn, app_id)[0]["id"]
    key = f"a{app_id}-r{rid}-{day(1)}"
    assert f'data-coming="{key}"' in section(client.get("/").text, "today")
    assert client.post("/api/coming/seen", json={"key": key, "date": day(1)}, headers=XLIFE).json() == {"ok": True}
    assert "드레스 투어" not in section(client.get("/briefing").text, "today")
    assert "드레스 투어" not in section(client.get("/").text, "today")
    client.post("/api/coming/seen", json={"key": key, "date": day(1), "undo": True}, headers=XLIFE)
    assert "드레스 투어" in section(client.get("/briefing").text, "today")
    client.post("/api/coming/seen", json={"key": key, "date": day(1)}, headers=XLIFE)
    app_repo.update_record(me_conn, rid, {"title": "드레스 투어", "due": day(2), "status": "예정"})
    assert "드레스 투어" in section(client.get("/briefing").text, "today")  # a moved date shows it again
    assert client.post("/api/coming/seen", json={"key": "", "date": "x"}, headers=XLIFE).status_code == 400


def test_the_home_keeps_the_members_app_order(client, me_conn, app_id):
    other = app_repo.create_app(me_conn, wedding("이사 준비"))
    order = [f"app{other}", "stocks", f"app{app_id}", "benefits"]
    assert client.post("/api/prefs/app-order", json={"order": order}, headers=XLIFE).json() == {"ok": True}
    grid = client.get("/").text
    keys = [k for k in order if f'data-app-key="{k}"' in grid]
    assert keys == order
    assert sorted(keys, key=lambda k: grid.index(f'data-app-key="{k}"')) == order
    assert client.post("/api/prefs/app-order", json={"order": ["<x>"]}, headers=XLIFE).status_code == 400
