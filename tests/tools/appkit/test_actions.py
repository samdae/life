"""What is done to an app as a whole (life/tools/appkit/actions.py): every action through its own
address and through actions.run the way the chat calls it, with the same checks either way."""

from __future__ import annotations

import pytest

from life.core import actions, auth, events
from life.core import family as family_repo
from life.core.actions import ActionError
from life.core.context import Ctx
from life.tools.appkit import code as app_code
from life.tools.appkit import repo as app_repo
from life.tools.appkit.spec import validate_spec

from tests.support.web import XLIFE
from tests.tools.appkit.test_code import CODE, watch_spec

HER_PASSWORD = "her own long password"
KEYS = ["app.account_delete", "app.account_set", "app.activate", "app.archive", "app.delete", "app.job_run",
        "app.purge", "app.remind", "app.restore", "app.share", "app.undo"]


def wedding(name="결혼 준비") -> dict:
    return validate_spec({
        "name": name, "icon": "💍", "description": "일정과 할 일", "color": "pink", "keywords": [],
        "collections": [{"key": "tasks", "label": "할 일", "single": False, "fields": [
            {"key": "title", "label": "할 일", "type": "text", "options": [], "required": True, "unit": ""}]}],
        "links": [],
    })


def task(conn, app_id: int, title: str) -> int:
    return app_repo.add_record(conn, app_id, {"title": title}, "tasks")


@pytest.fixture
def app_id(me_conn):
    return app_repo.create_app(me_conn, wedding(), shared=True)


@pytest.fixture
def ctx(me_conn):
    """The first member (who makes the apps of these tests), as the chat's worker holds them."""
    return Ctx(me=me_conn, member_id=1, is_admin=True)


@pytest.fixture
def wife(life_home, me_conn, password_set):
    return family_repo.add_member(me_conn, "아내")


@pytest.fixture
def her_ctx(wife):
    with Ctx.for_member(wife) as her:
        yield her


@pytest.fixture
def her(client, wife, me_conn):
    """The second member's browser. `client` first: the first member logs in while they are alone."""
    from fastapi.testclient import TestClient

    from life.boot import create_app

    auth.set_password(me_conn, HER_PASSWORD, wife)
    with TestClient(create_app()) as browser:
        r = browser.post("/login", data={"member": str(wife), "password": HER_PASSWORD}, follow_redirects=False)
        assert r.status_code == 303
        yield browser


@pytest.fixture
def ran():
    """The keys of the actions that ran, in order (the "action" event of life.core.actions.run)."""
    keys = []
    stop = events.on("action", lambda event: keys.append(event.data["key"]))
    yield keys
    stop()


def chat(ctx, key: str, args: dict, **more):
    return actions.run(ctx, key, args, source="chat", **more)


def refused(ctx, key: str, args: dict, **more) -> tuple[int, str]:
    with pytest.raises(ActionError) as caught:
        chat(ctx, key, args, **more)
    return caught.value.status, caught.value.message


def post(browser, path: str, body=None):
    return browser.post(path, json=body, headers=XLIFE)


def error(response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]


# --- the list the chat's model reads -----------------------------------------------------------------


def test_the_app_actions_are_registered_with_how_each_is_confirmed():
    import life.tools.appkit.routes  # noqa: F401  (a domain's front door registers its actions)

    rows = {row["key"]: row for row in actions.catalog() if row["key"].startswith("app.")}
    assert sorted(rows) == KEYS
    for key, row in rows.items():
        act = actions.get(key)
        assert row["label"] and row["help"] and act.describe is not None, key
        assert list(act.params)[0] == "app_id" and act.params["app_id"].type == "int", key
        assert all(p.description for p in act.params.values()), key
        assert row["confirm"] == ("type_name" if key == "app.purge" else "card"), key
    secret = [key for key, row in rows.items() if row.get("screen_only")]
    assert secret == ["app.account_delete", "app.account_set"]
    assert all(rows[key]["params"] == {} and actions.get(key).secret for key in secret)  # nothing for a model to fill
    assert rows["app.share"]["params"]["shared"]["type"] == "bool"
    assert rows["app.remind"]["params"]["on"]["type"] == "bool"
    assert rows["app.job_run"]["params"]["job_key"] == {
        "type": "str", "description": "자동 작업의 key (앱 설계의 jobs에 적힌 key)", "required": True}


# --- 보관하기, 되살리기 --------------------------------------------------------------------------------


def test_archive_and_activate_through_the_status_address(client, me_conn, app_id, ran):
    assert post(client, f"/api/apps/{app_id}/status", {"status": "archived"}).json() == {"ok": True}
    assert app_repo.get_app(me_conn, app_id)["status"] == "archived"
    assert post(client, f"/api/apps/{app_id}/status", {"status": "active"}).json() == {"ok": True}
    assert app_repo.get_app(me_conn, app_id)["status"] == "active"
    assert ran == ["app.archive", "app.activate"]
    assert error(post(client, f"/api/apps/{app_id}/status", {"status": "gone"})) == (400, "요청 내용을 확인해 주세요.")
    assert post(client, f"/api/apps/{app_id}/status").status_code == 400
    assert error(post(client, "/api/apps/999/status", {"status": "archived"})) == (404, "그 앱을 찾을 수 없어요.")
    assert client.post(f"/api/apps/{app_id}/status", json={"status": "archived"}).status_code == 403  # no X-Life
    assert ran == ["app.archive", "app.activate"]


def test_archive_and_activate_from_the_chat(ctx, me_conn, app_id):
    card = actions.describe(ctx, "app.archive", {"app_id": app_id})
    assert card["confirm"] == "card" and card["label"] == "앱 보관하기"
    assert card["text"] == "'결혼 준비' 앱을 보관해요. 기록은 그대로 남고 설정에서 되살릴 수 있어요."
    assert chat(ctx, "app.archive", {"app_id": app_id}) == {"app_id": app_id, "name": "결혼 준비", "status": "archived"}
    assert app_repo.get_app(me_conn, app_id)["status"] == "archived"
    assert "'결혼 준비' 앱을 되살려요." in actions.describe(ctx, "app.activate", {"app_id": app_id})["text"]
    assert chat(ctx, "app.activate", {"app_id": app_id})["status"] == "active"
    assert app_repo.get_app(me_conn, app_id)["status"] == "active"
    assert refused(ctx, "app.archive", {"app_id": 999}) == (404, "그 앱을 찾을 수 없어요.")
    assert refused(ctx, "app.archive", {"app_id": "1"}) == (400, "요청 내용을 확인해 주세요.")
    assert refused(ctx, "app.archive", {}) == (400, "요청 내용을 확인해 주세요.")
    with pytest.raises(ActionError):
        actions.describe(ctx, "app.archive", {"app_id": 999})


def test_an_app_of_another_member_alone_is_not_there_for_any_action(ctx, her_ctx, me_conn):
    hers = app_repo.create_app(her_ctx.me, wedding("내 일기"))  # 나만: the first member does not see it
    more = {"app.share": {"shared": True}, "app.remind": {"on": True}, "app.job_run": {"job_key": "check"},
            "app.account_set": {"key": "camp"}, "app.account_delete": {"key": "camp"}}
    for key in KEYS:
        with pytest.raises(ActionError) as caught:  # as its address calls it: nothing tells that it is there
            actions.run(ctx, key, {"app_id": hers, **more.get(key, {})}, typed="내 일기")
        assert caught.value.status == 404, key
    assert app_repo.get_app(her_ctx.me, hers)["status"] == "active"
    assert chat(her_ctx, "app.archive", {"app_id": hers})["status"] == "archived"  # she may


# --- 지우기, 지운 앱 되살리기, 완전히 지우기 ------------------------------------------------------------


def test_delete_restore_and_purge_through_their_addresses(client, her, me_conn, app_id, ran):
    task(me_conn, app_id, "드레스 투어")
    assert error(post(client, f"/api/apps/{app_id}/delete")) == (409, "보관한 앱만 지울 수 있어요. 먼저 보관해 주세요.")
    app_repo.set_app_status(me_conn, app_id, "archived")
    assert error(post(her, f"/api/apps/{app_id}/delete")) == (403, "앱을 만든 사람만 지울 수 있어요.")
    assert post(client, f"/api/apps/{app_id}/delete").json() == {"ok": True, "kept": 1}
    assert app_repo.get_app(me_conn, app_id) is None and app_repo.get_app(me_conn, app_id, deleted=True) is not None
    assert error(post(client, f"/api/apps/{app_id}/delete")) == (404, "그 앱을 찾을 수 없어요.")

    assert error(post(her, f"/api/apps/{app_id}/restore")) == (403, "앱을 만든 사람만 할 수 있어요.")
    assert post(client, f"/api/apps/{app_id}/restore").json() == {"ok": True}
    assert app_repo.get_app(me_conn, app_id)["status"] == "archived"
    assert error(post(client, f"/api/apps/{app_id}/restore")) == (404, "그 앱을 찾을 수 없어요.")  # not deleted

    post(client, f"/api/apps/{app_id}/delete")
    assert error(post(her, f"/api/apps/{app_id}/purge", {"name": "결혼 준비"})) == (403, "앱을 만든 사람만 할 수 있어요.")
    for wrong in ({"name": "결혼"}, {"name": 3}, {}, None):
        assert error(post(client, f"/api/apps/{app_id}/purge", wrong)) == (400, "앱 이름을 그대로 적어 주세요."), wrong
    assert error(post(client, "/api/apps/999/purge", {"name": "결혼 준비"})) == (404, "그 앱을 찾을 수 없어요.")
    assert post(client, f"/api/apps/{app_id}/purge", {"name": " 결혼 준비 "}).json() == {"ok": True, "removed": 1}
    assert app_repo.get_app(me_conn, app_id, deleted=None) is None and app_repo.list_records(me_conn, app_id) == []
    assert ran == ["app.delete", "app.restore", "app.delete", "app.purge"]


def test_delete_restore_and_purge_from_the_chat(ctx, her_ctx, me_conn, app_id):
    task(me_conn, app_id, "드레스 투어")
    task(me_conn, app_id, "청첩장")
    assert refused(ctx, "app.delete", {"app_id": app_id}) == (409, "보관한 앱만 지울 수 있어요. 먼저 보관해 주세요.")
    chat(ctx, "app.archive", {"app_id": app_id})
    assert refused(her_ctx, "app.delete", {"app_id": app_id}) == (403, "앱을 만든 사람만 지울 수 있어요.")
    with pytest.raises(ActionError):
        actions.describe(her_ctx, "app.delete", {"app_id": app_id})  # no card for what would be refused
    assert "'결혼 준비' 앱을 지워요. 기록 2건은 남아서" in actions.describe(ctx, "app.delete", {"app_id": app_id})["text"]
    assert chat(ctx, "app.delete", {"app_id": app_id}) == {"app_id": app_id, "name": "결혼 준비", "kept": 2}
    assert app_repo.get_app(me_conn, app_id) is None and len(app_repo.list_records(me_conn, app_id)) == 2

    assert refused(her_ctx, "app.restore", {"app_id": app_id}) == (403, "앱을 만든 사람만 할 수 있어요.")
    assert actions.describe(ctx, "app.restore", {"app_id": app_id})["text"] == "지운 '결혼 준비' 앱을 보관함으로 되살려요."
    assert chat(ctx, "app.restore", {"app_id": app_id}) == {"app_id": app_id, "name": "결혼 준비"}
    assert app_repo.get_app(me_conn, app_id)["status"] == "archived"
    assert refused(ctx, "app.restore", {"app_id": app_id}) == (404, "그 앱을 찾을 수 없어요.")

    chat(ctx, "app.delete", {"app_id": app_id})
    card = actions.describe(ctx, "app.purge", {"app_id": app_id})
    assert card["confirm"] == "type_name" and card["type"] == "결혼 준비"  # what the member must type
    assert "'결혼 준비' 앱과 기록 2건을 모두 없애요." in card["text"] and "되돌릴 수 없어요" in card["text"]
    assert refused(ctx, "app.purge", {"app_id": app_id}) == (400, "이름을 그대로 적어 주세요.")
    assert refused(ctx, "app.purge", {"app_id": app_id}, typed="결혼") == (400, "이름을 그대로 적어 주세요.")
    assert refused(her_ctx, "app.purge", {"app_id": app_id}, typed="결혼 준비") == (403, "앱을 만든 사람만 할 수 있어요.")
    assert len(app_repo.list_records(me_conn, app_id)) == 2
    assert chat(ctx, "app.purge", {"app_id": app_id}, typed="결혼 준비") == {
        "app_id": app_id, "name": "결혼 준비", "removed": 2}
    assert app_repo.get_app(me_conn, app_id, deleted=None) is None and app_repo.list_records(me_conn, app_id) == []
    assert refused(ctx, "app.purge", {"app_id": app_id}, typed="결혼 준비") == (404, "그 앱을 찾을 수 없어요.")


# --- 같이 쓰기, 날짜 알림, 되돌리기 ---------------------------------------------------------------------


def test_share_remind_and_undo_through_their_addresses(client, her, me_conn, app_id, ran):
    assert error(post(her, f"/api/apps/{app_id}/share", {"shared": False})) == (403, "앱을 만든 사람만 바꿀 수 있어요.")
    assert error(post(client, f"/api/apps/{app_id}/share", {"shared": "no"})) == (400, "요청 내용을 확인해 주세요.")
    assert error(post(client, "/api/apps/999/share", {"shared": "no"})) == (400, "요청 내용을 확인해 주세요.")
    assert error(post(client, "/api/apps/999/share", {"shared": True})) == (404, "그 앱을 찾을 수 없어요.")
    assert post(client, f"/api/apps/{app_id}/share", {"shared": False}).json() == {"ok": True, "shared": False}
    assert app_repo.get_app(me_conn, app_id)["shared"] is False
    assert error(post(her, f"/api/apps/{app_id}/share", {"shared": True})) == (404, "그 앱을 찾을 수 없어요.")  # 나만 now
    assert post(client, f"/api/apps/{app_id}/share", {"shared": True}).json() == {"ok": True, "shared": True}

    assert error(post(client, f"/api/apps/{app_id}/remind", {"on": 1})) == (400, "요청 내용을 확인해 주세요.")
    assert post(her, f"/api/apps/{app_id}/remind", {"on": False}).json() == {"ok": True, "remind": False}  # any member
    assert app_repo.get_app(me_conn, app_id)["remind"] is False
    assert post(client, f"/api/apps/{app_id}/remind", {"on": True}).json() == {"ok": True, "remind": True}

    assert error(post(client, f"/api/apps/{app_id}/undo")) == (409, "되돌릴 이전 설계가 없어요.")
    app_repo.update_app_spec(me_conn, app_id, wedding("결혼 준비 2"))
    assert post(client, f"/api/apps/{app_id}/undo").json() == {"ok": True}
    assert app_repo.get_app(me_conn, app_id)["name"] == "결혼 준비"
    assert ran == ["app.share", "app.share", "app.remind", "app.remind", "app.undo"]

    app_repo.set_app_status(me_conn, app_id, "archived")  # only an app in use
    assert error(post(client, f"/api/apps/{app_id}/remind", {"on": True})) == (404, "그 앱을 찾을 수 없어요.")
    assert error(post(client, f"/api/apps/{app_id}/undo")) == (404, "그 앱을 찾을 수 없어요.")


def test_share_remind_and_undo_from_the_chat(ctx, her_ctx, me_conn, app_id):
    assert refused(her_ctx, "app.share", {"app_id": app_id, "shared": False}) == (403, "앱을 만든 사람만 바꿀 수 있어요.")
    assert refused(ctx, "app.share", {"app_id": app_id}) == (400, "요청 내용을 확인해 주세요.")
    text = actions.describe(ctx, "app.share", {"app_id": app_id, "shared": False})["text"]
    assert text.startswith("'결혼 준비' 앱을 나만 보게 해요.")
    assert chat(ctx, "app.share", {"app_id": app_id, "shared": False}) == {
        "app_id": app_id, "name": "결혼 준비", "shared": False}
    assert app_repo.get_app(me_conn, app_id)["shared"] is False and app_repo.get_app(her_ctx.me, app_id) is None
    assert "가족과 같이 써요" in actions.describe(ctx, "app.share", {"app_id": app_id, "shared": True})["text"]
    assert chat(ctx, "app.share", {"app_id": app_id, "shared": True})["shared"] is True

    assert actions.describe(ctx, "app.remind", {"app_id": app_id, "on": False})["text"] == "'결혼 준비' 앱의 날짜 알림을 꺼요."
    assert chat(her_ctx, "app.remind", {"app_id": app_id, "on": False}) == {
        "app_id": app_id, "name": "결혼 준비", "remind": False}
    assert app_repo.get_app(me_conn, app_id)["remind"] is False
    assert chat(ctx, "app.remind", {"app_id": app_id, "on": True})["remind"] is True

    assert refused(ctx, "app.undo", {"app_id": app_id}) == (409, "되돌릴 이전 설계가 없어요.")
    app_repo.update_app_spec(me_conn, app_id, wedding("결혼 준비 2"))
    assert "'결혼 준비 2' 앱을 바로 전 설계와 화면으로" in actions.describe(ctx, "app.undo", {"app_id": app_id})["text"]
    assert chat(ctx, "app.undo", {"app_id": app_id}) == {"app_id": app_id, "name": "결혼 준비 2"}
    assert app_repo.get_app(me_conn, app_id)["name"] == "결혼 준비"

    chat(ctx, "app.archive", {"app_id": app_id})
    assert refused(ctx, "app.remind", {"app_id": app_id, "on": True}) == (404, "그 앱을 찾을 수 없어요.")
    assert refused(ctx, "app.undo", {"app_id": app_id}) == (404, "그 앱을 찾을 수 없어요.")


# --- the app's server code: a job now, the member's accounts ------------------------------------------


def test_a_job_runs_now_through_its_address(client, me_conn, ran):
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    assert error(post(client, f"/api/apps/{app_id}/jobs/nope/run")) == (400, "이 앱에 그런 자동 작업은 없어요.")
    assert error(post(client, "/api/apps/999/jobs/check/run")) == (404, "그 앱을 찾을 수 없어요.")
    out = post(client, f"/api/apps/{app_id}/jobs/check/run").json()
    assert out == {"ok": False, "error": "앱 코드가 아직 없어요.", "result": None, "logs": []}
    app_code.write_code(app_id, CODE)
    out = post(client, f"/api/apps/{app_id}/jobs/check/run").json()
    assert sorted(out) == ["error", "logs", "ok", "result"] and out["ok"] is True and out["error"] is None
    assert "no account" in "\n".join(out["logs"])
    assert ran == ["app.job_run", "app.job_run"]
    family_runs = app_repo.list_job_runs(me_conn, app_id, "check")
    assert [(r["manual"], r["member_id"], r["ok"]) for r in family_runs] == [(1, 1, 1), (1, 1, 0)]
    app_repo.set_app_status(me_conn, app_id, "archived")
    assert error(post(client, f"/api/apps/{app_id}/jobs/check/run")) == (404, "그 앱을 찾을 수 없어요.")


def test_a_job_runs_now_from_the_chat(ctx, me_conn):
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    app_code.write_code(app_id, CODE)
    assert refused(ctx, "app.job_run", {"app_id": app_id, "job_key": "nope"}) == (400, "이 앱에 그런 자동 작업은 없어요.")
    assert refused(ctx, "app.job_run", {"app_id": app_id}) == (400, "요청 내용을 확인해 주세요.")
    card = actions.describe(ctx, "app.job_run", {"app_id": app_id, "job_key": "check"})
    assert card["text"] == "'캠핑 빈자리' 앱의 자동 작업 '빈자리 확인'을(를) 지금 한 번 실행해요."
    out = chat(ctx, "app.job_run", {"app_id": app_id, "job_key": "check"})
    assert sorted(out) == ["error", "logs", "ok", "result"] and out["ok"] is True
    assert len(app_repo.list_job_runs(me_conn, app_id, "check")) == 1
    chat(ctx, "app.archive", {"app_id": app_id})
    assert refused(ctx, "app.job_run", {"app_id": app_id, "job_key": "check"}) == (404, "그 앱을 찾을 수 없어요.")


def test_account_values_go_through_the_screen(client, me_conn, ran):
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    base = f"/api/apps/{app_id}/accounts"
    assert error(post(client, "/api/apps/999/accounts/camp", {"values": {}})) == (404, "그 앱을 찾을 수 없어요.")
    assert error(post(client, f"{base}/nope", {"values": {"id": "me", "password": "pw"}})) == (
        400, "이 앱에 그런 계정은 없어요.")
    for body in (None, {}, {"values": "me"}, {"values": ["me"]}):
        assert error(post(client, f"{base}/camp", body)) == (400, "계정 값이 올바르지 않아요."), body
    assert error(post(client, f"{base}/camp", {"values": {"id": "me"}})) == (400, "계정의 칸을 모두 채워 주세요.")
    assert not app_code.account_filled(1, app_id, "camp") and ran == []
    assert post(client, f"{base}/camp", {"values": {"id": "me", "password": "pw"}}).json() == {"ok": True}
    assert app_code.account_filled(1, app_id, "camp")
    assert error(post(client, f"{base}/nope/delete")) == (404, "그 계정을 찾을 수 없어요.")
    assert error(post(client, "/api/apps/999/accounts/camp/delete")) == (404, "그 계정을 찾을 수 없어요.")
    assert post(client, f"{base}/camp/delete").json() == {"ok": True}
    assert not app_code.account_filled(1, app_id, "camp")
    assert post(client, f"{base}/camp/delete").json() == {"ok": True}  # nothing to remove is fine
    assert ran == ["app.account_set", "app.account_delete", "app.account_delete"]


def test_the_chat_cannot_touch_account_values(ctx, me_conn):
    app_id = app_repo.create_app(me_conn, watch_spec(), None)
    full = {"app_id": app_id, "key": "camp", "values": {"id": "me", "password": "pw"}}
    assert refused(ctx, "app.account_set", full) == (403, "이 일은 화면에서 직접 해 주세요.")
    assert not app_code.account_filled(1, app_id, "camp")
    app_code.write_account(1, app_id, watch_spec()["accounts"][0], {"id": "me", "password": "pw"})
    assert refused(ctx, "app.account_delete", {"app_id": app_id, "key": "camp"}) == (403, "이 일은 화면에서 직접 해 주세요.")
    assert app_code.account_filled(1, app_id, "camp")
    for key in ("app.account_set", "app.account_delete"):  # the chat gets the screen to send the member to
        card = actions.describe(ctx, key, {"app_id": app_id})
        assert card["screen_only"] is True and card["url"] == f"/apps/{app_id}"
        assert card["text"] == "'캠핑 빈자리' 앱의 계정은 앱 메뉴의 '자동 작업 · 계정'에서 직접 넣거나 지워 주세요."
        assert "pw" not in str(card)
    assert actions.run(ctx, "app.account_delete", {"app_id": app_id, "key": "camp"}) == {  # the screen may
        "app_id": app_id, "name": "캠핑 빈자리", "key": "camp"}
    assert not app_code.account_filled(1, app_id, "camp")
    with pytest.raises(ActionError) as caught:
        actions.run(ctx, "app.account_set", {"app_id": app_id})  # no key: like an account that is not there
    assert (caught.value.status, caught.value.message) == (400, "이 앱에 그런 계정은 없어요.")
