"""Ctx in an app's container: BaseCtx whose four reaches outside the run are calls to life's app API
(`POST <LIFE_API>/internal/apps/run/<op>`, the run's token as Bearer). life answers each with the same
code its own process uses (life/tools/appkit/api.py), so the records go through the spec there and the
account values are only ever this app's, this member's. docs/impl/21-tools-toolkit.md"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from life_app.base import BaseCtx
from life_app.errors import AccountMissing, ToolkitError

TIMEOUT = 30
AI_TIMEOUT = 600  # the model may take minutes


class Api:
    """life's app API for one run."""

    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.token = token

    def call(self, op: str, payload: dict | None = None, *, timeout: float = TIMEOUT) -> Any:
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(f"{self.base}/internal/apps/run/{op}", data=body, method="POST", headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                answer = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                answer = json.loads(exc.read().decode("utf-8"))
            except ValueError:
                raise ToolkitError(f"life가 답하지 않았어요 ({exc.code}).") from None
        except (OSError, ValueError) as exc:
            raise ToolkitError(f"life에 닿지 못했어요: {exc}") from None
        if "error" in answer:
            raise (AccountMissing if answer.get("kind") == "account" else ToolkitError)(answer["error"])
        return answer.get("value")


class RemoteRecords:
    def __init__(self, api: Api):
        self.api = api

    def list(self, coll: str) -> list[dict]:
        return self.api.call("records.list", {"coll": coll})

    def add(self, coll: str, values: dict) -> dict:
        return self.api.call("records.add", {"coll": coll, "values": values})

    def update(self, record: dict, values: dict) -> dict:
        return self.api.call("records.update", {"id": record["id"], "values": values})

    def remove(self, record_id: int) -> None:
        self.api.call("records.remove", {"id": int(record_id)})

    def set_single(self, coll: str, values: dict) -> dict:
        return self.api.call("records.set", {"coll": coll, "values": values})

    def close(self) -> None:
        pass

    def dump(self) -> dict | None:
        return None  # life keeps a test run's records and gives them with the answer


class Ctx(BaseCtx):
    def __init__(self, *, app: dict, member_id: int, folder: Path, test: bool, api: Api):
        super().__init__(app=app, member_id=member_id, folder=folder, test=test)
        self.api = api
        self._records = RemoteRecords(api)

    def _ask(self, task: str, text: str, schema: dict | None) -> Any:
        return self.api.call("ai", {"task": task, "text": text, "schema": schema}, timeout=AI_TIMEOUT)

    def _push(self, note: dict) -> None:
        self.api.call("notify", note)

    def _account_values(self, key: str) -> dict | None:
        return self.api.call("account", {"key": key})
