"""What is done to an app as a whole, written once for the screen and the chat (life.core.actions).

    app.archive   app.activate          보관하기 / 되살리기
    app.delete    app.restore           지우기 (기록은 남김) / 지운 앱을 보관함으로
    app.purge                           완전히 지우기: the member types the app's name
    app.share     app.remind            같이 쓰기 / 나만, 날짜 알림 켜고 끄기
    app.undo      app.job_run           바로 전으로 되돌리기, 자동 작업 지금 실행
    app.account_set   app.account_delete    an account's values: secret, never through the chat

The routes of routes.py call these with actions.run and keep their own addresses and answers; the chat
offers the same keys. A function never trusts its caller: an app the member may not see (another
member's "나만" app) reads as missing through ctx.me, only the one who made an app deletes, restores,
purges or shares it, and the state an app must be in is looked at here.

Not actions, on purpose: records (the chat proposes record changes on cards of its own, through the
same store functions as the screens), and /call/{func} and /links/{index} (what an app's own screen
and the basic screen do).

docs/impl/22-tools-appkit.md "Actions"."""

from __future__ import annotations

import logging

from life.core import events
from life.core.actions import ActionError, Param, action
from life.tools.appkit import code as app_code
from life.tools.appkit import jobs as app_jobs
from life.tools.appkit import repo as app_repo
from life.tools.appkit import runner as app_runner

log = logging.getLogger("life.apps")

NOT_FOUND = "그 앱을 찾을 수 없어요."
APP_ID = Param("int", "앱 번호: 앱 목록에 [앱 N]으로 적힌 N")


# --- who may, and in what state ----------------------------------------------------------------------


def _app(ctx, app_id: int, *, deleted: bool | None = False) -> dict:
    """The app as ctx's member sees it (their own and the shared ones), or 404. deleted: False an app
    that is not deleted, True a deleted one, None whichever."""
    row = app_repo.get_app(ctx.me, app_id, deleted=deleted)
    if row is None:
        raise ActionError(404, NOT_FOUND)
    return row


def _active(ctx, app_id: int) -> dict:
    row = _app(ctx, app_id)
    if row["status"] != "active":
        raise ActionError(404, NOT_FOUND)
    return row


def _maker(ctx, row: dict, message: str) -> dict:
    if row["owner_id"] != ctx.member_id:
        raise ActionError(403, message)
    return row


def _deletable(ctx, app_id: int) -> dict:
    row = _maker(ctx, _app(ctx, app_id), "앱을 만든 사람만 지울 수 있어요.")
    if row["status"] != "archived":
        raise ActionError(409, "보관한 앱만 지울 수 있어요. 먼저 보관해 주세요.")
    return row


def _deleted(ctx, app_id: int) -> dict:
    """A deleted app, for the one who made it (to restore it)."""
    return _maker(ctx, _app(ctx, app_id, deleted=True), "앱을 만든 사람만 할 수 있어요.")


def _shareable(ctx, app_id: int) -> dict:
    return _maker(ctx, _app(ctx, app_id), "앱을 만든 사람만 바꿀 수 있어요.")


def _job(ctx, app_id: int, job_key: str) -> tuple[dict, dict]:
    row = _active(ctx, app_id)
    job = next((j for j in row["spec"].get("jobs") or [] if j["key"] == job_key), None)
    if job is None:
        raise ActionError(400, "이 앱에 그런 자동 작업은 없어요.")
    return row, job


def _named(row: dict) -> str:
    return f"‘{row['name']}’ 앱"


def _done(row: dict, **more) -> dict:
    return {"app_id": row["id"], "name": row["name"], **more}


# --- 보관하기, 되살리기 --------------------------------------------------------------------------------


@action("app.archive", label="앱 보관하기", params={"app_id": APP_ID},
        describe=lambda ctx, a: f"{_named(_app(ctx, a['app_id']))}을 보관해요. 기록은 그대로 남고 설정에서 되살릴 수 있어요.",
        help="쓰던 앱을 그만 쓰고 보관함으로 옮길 때. 기록은 그대로 남는다. 정리 글을 남기며 끝내는 ‘마무리’와는 다르다.")
def archive(ctx, app_id: int) -> dict:
    row = _app(ctx, app_id)
    app_repo.set_app_status(ctx.me, app_id, "archived")
    return _done(row, status="archived")


@action("app.activate", label="앱 되살리기", params={"app_id": APP_ID},
        outcome=lambda ctx, a, result: {"url": f"/apps/{a['app_id']}"},
        describe=lambda ctx, a: f"{_named(_app(ctx, a['app_id']))}을 되살려요. 앱 서랍에 다시 보이고 기록할 수 있어요.",
        help="보관했거나 마무리한 앱을 다시 쓸 때. 지운 앱은 먼저 app.restore로 보관함에 되살린다.")
def activate(ctx, app_id: int) -> dict:
    row = _app(ctx, app_id)
    app_repo.set_app_status(ctx.me, app_id, "active")
    return _done(row, status="active")


# --- 지우기, 지운 앱 되살리기, 완전히 지우기 ------------------------------------------------------------


def _describe_delete(ctx, a: dict) -> str:
    row = _deletable(ctx, a["app_id"])
    return (f"{_named(row)}을 지워요. 기록 {app_repo.count_records(ctx.me, row['id'])}건은 남아서 채팅에서 "
            "찾을 수 있고, 설정 > 지운 앱에서 되살릴 수 있어요.")


@action("app.delete", label="앱 지우기", params={"app_id": APP_ID}, describe=_describe_delete,
        help="보관한 앱을 보관함과 모든 목록에서 없앨 때. 기록은 남아서 채팅이 계속 찾는다. 쓰는 중인 앱은 먼저 "
             "보관해야 하고, 앱을 만든 사람만 할 수 있다.")
def delete(ctx, app_id: int) -> dict:
    """An archived app leaves every list and page; its records stay for the chat's lookups, and 설정 can
    restore or purge it. Only the one who made it."""
    row = _deletable(ctx, app_id)
    return _done(row, kept=app_repo.delete_app(ctx.me, app_id))


@action("app.restore", label="지운 앱 되살리기", params={"app_id": APP_ID},
        describe=lambda ctx, a: f"지운 {_named(_deleted(ctx, a['app_id']))}을 보관함으로 되살려요.",
        help="지운 앱을 보관함으로 되돌릴 때. 앱을 만든 사람만 할 수 있다.")
def restore(ctx, app_id: int) -> dict:
    """Bring a deleted app back to the archive."""
    row = _deleted(ctx, app_id)
    app_repo.restore_deleted_app(ctx.me, app_id)
    return _done(row)


def _purgeable(ctx, app_id: int) -> dict:
    """An app in any state (in use, archived or deleted), for the one who made it."""
    return _maker(ctx, _app(ctx, app_id, deleted=None), "앱을 만든 사람만 할 수 있어요.")


def purge_warning(row: dict, records: int) -> str:
    """What goes when the app is removed for good, as the member reads it: on the chat's card and on the
    sheet of the app's menu."""
    spec = row["spec"]
    code = ", 앱 코드와 저장한 계정" if spec.get("jobs") or spec.get("actions") or spec.get("accounts") else ""
    return f"{_named(row)}과 기록 {records}건{code}을 모두 없애요. 채팅에서도 더는 찾을 수 없고 되돌릴 수 없어요."


def _describe_purge(ctx, a: dict) -> str:
    row = _purgeable(ctx, a["app_id"])
    return purge_warning(row, app_repo.count_records(ctx.me, row["id"]))


@action("app.purge", label="앱 완전히 지우기", confirm="type_name", params={"app_id": APP_ID},
        describe=_describe_purge, confirm_name=lambda ctx, a: _purgeable(ctx, a["app_id"])["name"],
        help="앱을 기록, 코드, 저장한 계정까지 완전히 없앨 때. 쓰는 중인 앱, 보관한 앱, 지운 앱 모두 된다. 되돌릴 수 "
             "없어서 사용자가 앱 이름을 그대로 적어야 하고, 앱을 만든 사람만 할 수 있다. 기록을 남기려면 app.archive나 "
             "app.delete를 쓴다.")
def purge(ctx, app_id: int) -> dict:
    """Remove an app for good, whatever its state: the app, its records and the runs of its code (the
    database), then its folder and every member's values for its accounts (files). Nothing of another
    app is touched. The one who made it types its name. Refused while its code is running, and no run
    of it starts meanwhile."""
    row = _purgeable(ctx, app_id)
    try:
        with app_runner.closed(app_id):
            removed = app_repo.purge_app(ctx.me, app_id)
            clean = app_code.remove_all(app_id)
    except app_runner.Running:
        raise ActionError(409, "이 앱의 자동 작업이나 기능이 지금 실행되고 있어요. 끝난 뒤에 다시 해 주세요.") from None
    if not clean:
        log.warning("app %s is purged, but some of its files are held open: they go when life starts again",
                    app_id)
    events.publish("app.purged", member_id=ctx.member_id, app_id=app_id, name=row["name"])
    return _done(row, removed=removed)


def sweep_purged() -> list[int]:
    """At the server's start: what a purge could not remove then (a file some program held open) goes
    now. Only what is under the id of no app at all is touched. Returns the ids cleaned."""
    from life.core.db import conn as db_conn

    family = db_conn.connect_family()
    try:
        ids = app_repo.app_ids(family)
    finally:
        family.close()
    swept = app_code.sweep(ids)
    if swept:
        log.info("removed what was left of purged apps: %s", swept)
    return swept


# --- 같이 쓰기, 날짜 알림, 되돌리기 ---------------------------------------------------------------------


def _describe_share(ctx, a: dict) -> str:
    row = _shareable(ctx, a["app_id"])
    if a["shared"]:
        return f"{_named(row)}을 가족과 같이 써요. 가족 모두가 이 앱과 기록을 보고 쓸 수 있어요."
    return f"{_named(row)}을 나만 보게 해요. 가족이 적은 기록도 그대로 남지만 가족에게는 앱이 안 보여요."


@action("app.share", label="같이 쓰기 바꾸기",
        params={"app_id": APP_ID, "shared": Param("bool", "true: 가족과 같이 쓰기, false: 나만 쓰기")},
        describe=_describe_share,
        help="앱을 가족 모두가 보고 쓰게 하거나 나만 보게 바꿀 때. 앱을 만든 사람만 할 수 있다.")
def share(ctx, app_id: int, shared: bool) -> dict:
    """같이 쓰기 / 나만: whether the whole family sees the app. Only the one who made it."""
    row = _shareable(ctx, app_id)
    app_repo.set_app_shared(ctx.me, app_id, shared)
    return _done(row, shared=shared)


@action("app.remind", label="날짜 알림 켜고 끄기",
        params={"app_id": APP_ID, "on": Param("bool", "true: 알림 켜기, false: 알림 끄기")},
        describe=lambda ctx, a: f"{_named(_active(ctx, a['app_id']))}의 날짜 알림을 {'켜요' if a['on'] else '꺼요'}.",
        help="앱에 적은 날짜(마감, 예정일)를 미리 알려 주는 알림을 켜거나 끌 때.")
def remind(ctx, app_id: int, on: bool) -> dict:
    row = _active(ctx, app_id)
    app_repo.set_app_remind(ctx.me, app_id, on)
    return _done(row, remind=on)


@action("app.undo", label="바로 전으로 되돌리기", params={"app_id": APP_ID},
        describe=lambda ctx, a: f"{_named(_active(ctx, a['app_id']))}을 바로 전 설계와 화면, 코드로 되돌려요.",
        help="방금 고친 앱(스스로 고친 것도)을 고치기 전의 설계와 화면, 코드로 되돌릴 때. 한 단계만 되고, 다시 하면 고친 쪽으로 돌아온다.")
def undo(ctx, app_id: int) -> dict:
    row = _active(ctx, app_id)
    code_before = app_code.file_at(app_id, "HEAD~1", "app.py")  # the source's version before (git)
    if not app_repo.undo_app_spec(ctx.me, app_id):
        raise ActionError(409, "되돌릴 이전 설계가 없어요.")
    now = app_repo.get_app(ctx.me, app_id)
    app_code.save(app_id, code=code_before, spec=now["spec"], screen=now.get("screen_html"), message="되돌림")
    return _done(row)


# --- the app's server code: a job now, the member's accounts ------------------------------------------


def _describe_job_run(ctx, a: dict) -> str:
    row, job = _job(ctx, a["app_id"], a["job_key"])
    return f"{_named(row)}의 자동 작업 ‘{job['label']}’을(를) 지금 한 번 실행해요."


def _job_ran(ctx, a: dict, result: dict) -> dict:
    """In the chat: a run that failed is not "했어요"; the app's sheet shows the run and its lines."""
    if result["ok"]:
        return {}
    why = f" {str(result['error'])[:200]}" if result.get("error") else ""
    return {"text": f"돌려 봤지만 끝까지 가지 못했어요.{why}", "url": f"/apps/{a['app_id']}#accounts"}


@action("app.job_run", label="자동 작업 지금 실행",
        params={"app_id": APP_ID, "job_key": Param("str", "자동 작업의 key (앱 설계의 jobs에 적힌 key)")},
        describe=_describe_job_run, outcome=_job_ran,
        help="앱의 자동 작업을 다음 차례까지 기다리지 않고 지금 한 번 돌릴 때. 세 번 실패해 멈춘 작업도 "
             "이번에 성공하면 다시 돈다.")
def job_run(ctx, app_id: int, job_key: str) -> dict:
    """지금 실행, for the member who asks (their accounts, their pushes). It also starts a job again
    that stopped after three failures, when it succeeds. Returns what the screen shows: {ok, error,
    result, logs (the last 20 lines)}."""
    row, job = _job(ctx, app_id, job_key)
    result = app_jobs.run_job(row, job["key"], ctx.member_id, manual=True)
    return {"ok": bool(result.get("ok")), "error": result.get("error"), "result": result.get("result"),
            "logs": (result.get("logs") or [])[-20:]}


# An account's values never pass through the chat or a model: these two are secret (the chat gets the
# screen's address from `where` instead of running them). Of their arguments the chat reads the app
# alone (ACCOUNT_APP: where=True), which says whose screen; `key` is optional only so that the address
# can be asked with the app alone, and without a key the functions refuse like an unknown account.
ACCOUNT_APP = Param("int", APP_ID.description, where=True)
ACCOUNT_KEY = Param("str", "계정의 key (앱 설계의 accounts에 적힌 key)", required=False)


def _account_screen(ctx, a: dict) -> str:
    return f"/apps/{a['app_id']}#accounts"  # the page opens its 자동 작업 · 계정 sheet (ui/appbar.tsx)


def _describe_account(ctx, a: dict) -> str:
    return f"{_named(_app(ctx, a['app_id']))}의 계정은 앱 메뉴의 ‘자동 작업 · 계정’에서 직접 넣거나 지워 주세요."


@action("app.account_set", label="앱 계정 넣기", secret=True, where=_account_screen,
        params={"app_id": ACCOUNT_APP, "key": ACCOUNT_KEY,
                "values": Param("object", "계정의 칸마다 값 (화면에서만 받는다)", required=False)},
        describe=_describe_account,
        help="앱이 바깥 사이트에 로그인할 때 쓰는 계정을 넣거나 바꿀 때. 값은 채팅으로 받지 않는다: 앱 화면을 알려 준다.")
def account_set(ctx, app_id: int, key: str | None = None, values: dict | None = None) -> dict:
    """The member's own values for one account of the app (kept under secrets; never shown again)."""
    row = _app(ctx, app_id)
    account = next((a for a in row["spec"].get("accounts") or [] if a["key"] == key), None)
    if account is None:
        raise ActionError(400, "이 앱에 그런 계정은 없어요.")
    try:
        app_code.write_account(ctx.member_id, app_id, account, values)
    except ValueError as exc:
        raise ActionError(400, str(exc)) from None
    return _done(row, key=key)


@action("app.account_delete", label="앱 계정 지우기", secret=True, where=_account_screen,
        params={"app_id": ACCOUNT_APP, "key": ACCOUNT_KEY}, describe=_describe_account,
        help="저장해 둔 앱 계정 값을 지울 때. 채팅으로는 하지 않는다: 앱 화면을 알려 준다.")
def account_delete(ctx, app_id: int, key: str | None = None) -> dict:
    row = app_repo.get_app(ctx.me, app_id)
    if row is None or not any(a["key"] == key for a in row["spec"].get("accounts") or []):
        raise ActionError(404, "그 계정을 찾을 수 없어요.")
    app_code.delete_account(ctx.member_id, app_id, key)
    return _done(row, key=key)
