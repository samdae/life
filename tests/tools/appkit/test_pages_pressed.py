"""An app's pages pressed in Chromium (ui/app.page.tsx, app_screen.page.tsx, appbar.tsx): a record added
and deleted on the basic screen, the app archived from its menu and brought back, 완전히 지우기 asking
for the app's name, and 자동 작업 · 계정 with an account put in."""

from __future__ import annotations

from life.tools.appkit import repo as app_repo
from tests.tools.appkit.test_code import watch_spec
from tests.tools.appkit.test_screens_web import wedding

DIALOG_OK = ".lu-dialog-actions button:last-child"


def test_a_record_is_added_and_deleted_on_the_basic_screen(client, me_conn):
    app_id = app_repo.create_app(me_conn, wedding())

    def work(page):
        page.fill("#rec-tasks-title", "상견례")
        page.locator('[data-collection="tasks"] button[type=submit]').click()
        page.locator(".rec-row", has_text="상견례").wait_for()
        assert page.input_value("#rec-tasks-title") == ""  # the next record starts empty
        page.locator(".rec-row button[data-record-delete]").click()
        page.locator(".lu-dialog", has_text="이 기록을 지울까요?").wait_for()
        page.locator(DIALOG_OK).click()
        page.locator(".rec-row").wait_for(state="detached")

    html = client.use(f"/apps/{app_id}", work)
    assert "아직 기록이 없어요" in html and app_repo.count_records(me_conn, app_id) == 0


def test_the_menu_archives_and_the_notice_brings_back(client, me_conn):
    app_id = app_repo.create_app(me_conn, wedding())

    def work(page):
        page.locator(".appbar-menu summary").click()
        page.locator("button[data-app-status=archived]").click()
        page.locator(DIALOG_OK).click()
        page.locator(".notice", has_text="보관한 앱이에요").wait_for()
        assert page.locator(".appbar-menu").evaluate("el => el.open") is False  # done: the menu closed
        page.locator("button[data-app-status=active]").click()
        page.locator(".notice", has_text="보관한 앱이에요").wait_for(state="detached")

    client.use(f"/apps/{app_id}", work)
    assert app_repo.get_app(me_conn, app_id)["status"] == "active"


def test_purging_asks_for_the_apps_name(client, me_conn):
    app_id = app_repo.create_app(me_conn, wedding())

    def work(page):
        page.locator(".appbar-menu summary").click()
        page.locator("button[data-purge-open]").click()
        sheet = page.locator(".lu-sheet", has_text="그대로 적어 주세요")
        sheet.wait_for()
        button = sheet.locator(".lu-sheet-foot .btn-danger")
        assert button.is_disabled()
        page.fill("[data-delete-name]", "결혼")
        assert button.is_disabled()
        page.fill("[data-delete-name]", "결혼 준비")
        button.click()
        page.wait_for_url("**/apps")

    client.use(f"/apps/{app_id}", work)
    assert app_repo.get_app(me_conn, app_id, deleted=None) is None


def test_an_app_opened_for_its_accounts_shows_them_and_takes_one(client, me_conn):
    app_id = app_repo.create_app(me_conn, watch_spec(), None)

    def work(page):
        sheet = page.locator(".lu-sheet", has_text="자동 작업 · 계정")
        sheet.wait_for()  # /apps/<id>#accounts opens it by itself
        assert "빈자리 확인" in sheet.inner_text() and "아직 없어요" in sheet.inner_text()
        sheet.locator("button", has_text="넣기").click()
        form = page.locator(".lu-sheet", has_text="life 서버에만 저장되고")
        form.wait_for()
        page.fill("#acc-camp-id", "me")
        page.fill("#acc-camp-password", "test-only")
        form.locator(".lu-sheet-foot .btn-primary").click()
        page.locator(".lu-sheet", has_text="넣었어요").wait_for()  # the sheet again, with what is saved now

    client.use(f"/apps/{app_id}#accounts", work)
    accounts = client.get(f"/api/apps/{app_id}/accounts").json()["accounts"]
    assert accounts[0]["filled"] is True


def test_the_apps_screen_is_answered_from_life_and_says_its_errors(client, me_conn):
    from tests.tools.appkit.test_screens_web import SCREEN

    app_id = app_repo.create_app(me_conn, wedding(), SCREEN)
    app_repo.add_record(me_conn, app_id, {"title": "상견례"}, "tasks")
    app_repo.add_record(me_conn, app_id, {"title": "청첩장"}, "tasks")

    def work(page):
        screen = page.frame_locator("iframe[data-app-frame]")
        screen.locator("#a", has_text="2").wait_for()  # life.list("tasks") answered through the bridge

    client.use(f"/apps/{app_id}", work)

    broken = app_repo.create_app(me_conn, wedding(), '<main></main><script>window.nothing.here()</script>')

    def fails(page):
        page.locator("[data-frame-error]:not([hidden])").wait_for()
        link = page.locator("[data-fix-link]").get_attribute("href")
        assert link.startswith("/chat?say=") and "%ED%99%94%EB%A9%B4%20%EC%98%A4%EB%A5%98" in link  # 화면 오류

    html = client.use(f"/apps/{broken}", fails, expected_error="reading 'here'")
    assert "화면에서 오류가 났어요" in html
