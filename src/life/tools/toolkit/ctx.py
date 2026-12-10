"""Ctx in life's own process: the app SDK's BaseCtx (life_app/base.py) with its four reaches outside the
run done here, directly: the records in the member's database (or memory in a test run), the model,
web push, the account files. docs/impl/21-tools-toolkit.md

The same object serves an app's container: life's app API (tools/appkit/api.py) keeps one per run and
answers the container's records, ai, notify and account calls with it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from life.tools.toolkit import records as _records
from life_app.base import (DIFF_KEEP, EXTRACT_CHARS, MAX_AI_CALLS, MAX_NOTIFICATIONS,  # noqa: F401
                           BaseCtx, wrapped_schema)


class Ctx(BaseCtx):
    """Everything an app's code may use. See life_app.base and toolkit.md."""

    def __init__(self, *, app: dict, member_id: int, folder: Path, test: bool, seed: list[dict] | None = None):
        super().__init__(app=app, member_id=member_id, folder=folder, test=test)
        self._records = (_records.MemoryRecords(app["spec"], seed or []) if test
                         else _records.DbRecords(member_id, app["id"]))

    def _ask(self, task: str, text: str, schema: dict | None) -> Any:
        from life.core.llm.provider import get_provider, render_prompt

        prompt = render_prompt("app_ai", app=self.app["name"], task=task, data=text)
        return get_provider().run("app_ai", prompt, schema=wrapped_schema(schema), tier="normal").data.get("result")

    def _push(self, note: dict) -> None:
        from life.core.db import conn as db_conn
        from life.core.push import send_push

        conn = db_conn.connect_member(self.member_id)
        try:
            send_push(conn, {"title": f"{self.app['name']}: {note['title']}", "body": note["body"],
                             "url": note.get("url") or f"/apps/{self.app['id']}", "tag": f"app-{self.app['id']}"})
        finally:
            conn.close()

    def _account_values(self, key: str) -> dict | None:
        from life.tools.appkit import code

        return code.read_account(self.member_id, self.app["id"], key)
