"""An app that fixes itself (life.assistant.builder.heal): a stopped job goes to Claude Code (the fake
driver), life's check and a real run decide, the owner hears what happened, and 바로 전으로 되돌리기
takes the code back too."""

from __future__ import annotations

import json

import pytest

from life.assistant.builder import heal, session
from life.core import actions, events
from life.core.context import Ctx
from life.core.db import conn as db_conn
from life.tools.appkit import code as app_code
from life.tools.appkit import jobs as app_jobs
from life.tools.appkit import repo as app_repo

from tests.assistant.builder.helpers import SCREEN
from tests.assistant.builder.test_engine import driver, spec_with_job  # noqa: F401 - the fixture

BROKEN = 'def check(ctx):\n    raise ValueError("사이트 모양이 바뀌었어요")\n'
FIXED = 'def check(ctx):\n    ctx.store("tasks", {"title": "새 일", "status": "예정"}, key=("title",))\n'


@pytest.fixture
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(heal, "_push", lambda member_id, app, title, body: sent.append((title, body)))
    return sent


def broken_app(me_conn) -> int:
    spec = spec_with_job()
    app_id = app_repo.create_app(me_conn, spec, SCREEN)
    app_code.save(app_id, code=BROKEN, spec=spec, screen=SCREEN, message="만듦")
    session.remember(app_id, {"engine": session.ENGINE, "session": "made-it"})
    return app_id


def test_a_stopped_job_is_fixed_tried_for_real_and_can_be_taken_back(me_conn, driver, pushes):
    app_id = broken_app(me_conn)
    heard = []
    stop = events.on("app.job_stopped", heard.append)
    try:
        app = app_repo.get_app(me_conn, app_id)
        for _ in range(app_jobs.FAILS_TO_STOP):
            assert app_jobs.run_job(app, "check", db_conn.OWNER_ID)["ok"] is False
    finally:
        stop()
    assert [(e.data["app_id"], e.data["job"], e.member_id) for e in heard] == [(app_id, "check", db_conn.OWNER_ID)]
    driver.steps([{"files": {"app.py": FIXED}, "events": [{"type": "say", "text": "사이트의 표 모양이 바뀌어 고쳤어요."}]}])
    assert heal.heal(app_id, "check", db_conn.OWNER_ID) == "fixed"
    req = driver.requests()[0]
    assert req["session"] == "made-it" and req["mode"] == "build" and "사이트 모양이 바뀌었어요" in req["prompt"]
    assert app_code.read_code(app_id) == FIXED
    assert app_code.history(app_id)[0]["message"] == "스스로 고침: 확인"
    assert app_repo.list_records(me_conn, app_id, "tasks")[0]["values"]["title"] == "새 일"  # the real run
    assert pushes == [("결혼 준비: '확인'을 고쳤어요",
                       "사이트의 표 모양이 바뀌어 고쳤어요.\n이상하면 앱에서 '바로 전으로 되돌리기'를 눌러 주세요.")]
    ctx = Ctx(me=me_conn, member_id=db_conn.OWNER_ID, is_admin=True)
    actions.run(ctx, "app.undo", {"app_id": app_id}, source="chat")
    assert app_code.read_code(app_id) == BROKEN and app_code.history(app_id)[0]["message"] == "되돌림"


def test_a_fix_that_does_not_pass_leaves_the_app_and_says_so_and_tries_are_capped(me_conn, driver, pushes):
    app_id = broken_app(me_conn)
    still = {"files": {"app.py": BROKEN}, "events": [{"type": "say", "text": "고쳤어요."}]}
    driver.steps([still] * (session.MAX_FIXES + 1) * heal.MAX_PER_DAY)
    assert heal.heal(app_id, "check", db_conn.OWNER_ID) == "not_fixed"
    assert len(driver.requests()) == session.MAX_FIXES + 1  # life's check sent it back each time
    assert app_code.history(app_id)[0]["message"] == "만듦" and pushes[0][0] == "결혼 준비: '확인'을 고치지 못했어요"
    assert heal.heal(app_id, "check", db_conn.OWNER_ID) == "not_fixed"
    assert heal.heal(app_id, "check", db_conn.OWNER_ID) == "skipped"  # MAX_PER_DAY tries a day
    assert json.loads((app_code.app_dir(app_id) / heal.HEAL_FILE).read_text())
