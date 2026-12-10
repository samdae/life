"""life's app API: what an app's container reaches life for (life_app.remote). docs/impl/22-tools-appkit.md
"Server code", docs/APP_CONTAINER.md

A run in a container gets a session: a random token, the app, the member, test or not, and a ctx of
life's own (life.tools.toolkit.Ctx) that answers the calls the same way a run in life's process would.
`POST /internal/apps/run/<op>` with `Authorization: Bearer <token>`:

    records.list {coll}            records.add {coll, values}     records.update {id, values}
    records.remove {id}            records.set {coll, values}
    ai {task, text, schema}        notify {title, body, url}      account {key}

The answer is {"value": ...} or {"error": "...", "kind": "account"|"toolkit"} with a 4xx status. A
session ends with its run (the runner closes it) or when its time is up; its token is good for
nothing else: no other app's records, no other member, no page of life. A request that came through
the Cloudflare tunnel is refused: the containers are on this machine."""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from life.tools.toolkit import Ctx
from life_app.base import MAX_AI_CALLS, MAX_NOTIFICATIONS
from life_app.errors import AccountMissing, ToolkitError

PATH = "/internal/apps/run/"


@dataclass
class Session:
    token: str
    app: dict
    member_id: int
    test: bool
    ctx: Ctx
    expires: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    ai_calls: int = 0
    pushes: int = 0


_sessions: dict[str, Session] = {}
_guard = threading.Lock()


def open_session(app: dict, member_id: int, *, folder: Path, test: bool, seed: list[dict] | None,
                 seconds: float) -> Session:
    """A session for one run in a container, good for `seconds`."""
    ctx = Ctx(app=app, member_id=member_id, folder=folder, test=test, seed=seed)
    session = Session(token=secrets.token_urlsafe(32), app=ctx.app, member_id=member_id, test=test, ctx=ctx,
                      expires=time.monotonic() + seconds)
    with _guard:
        _drop_expired()
        _sessions[session.token] = session
    return session


def close_session(session: Session) -> dict | None:
    """End the session; returns the records of a test run (what the run wrote, in memory)."""
    with _guard:
        _sessions.pop(session.token, None)
    with session.lock:
        try:
            return session.ctx.dump_records()
        finally:
            session.ctx.close()


def _drop_expired() -> None:
    now = time.monotonic()
    for token in [t for t, s in _sessions.items() if s.expires < now]:
        s = _sessions.pop(token)
        try:
            s.ctx.close()
        except Exception:  # noqa: BLE001 - an expired session is let go whatever its state
            pass


def find(token: str | None) -> Session | None:
    if not token:
        return None
    with _guard:
        session = _sessions.get(token)
    if session is None or session.expires < time.monotonic():
        return None
    return session


class Refused(Exception):
    def __init__(self, status: int, message: str, kind: str = "toolkit"):
        super().__init__(message)
        self.status, self.kind = status, kind


def _str(payload: dict, key: str, limit: int = 200) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value or len(value) > limit:
        raise Refused(400, f"'{key}' 값이 올바르지 않아요.")
    return value


def _values(payload: dict) -> dict:
    values = payload.get("values")
    if not isinstance(values, dict):
        raise Refused(400, "기록 값이 올바르지 않아요.")
    return values


def _id(payload: dict) -> int:
    value = payload.get("id")
    if not isinstance(value, int) or isinstance(value, bool):
        raise Refused(400, "기록 번호가 올바르지 않아요.")
    return value


def _ai(s: Session, p: dict) -> Any:
    s.ai_calls += 1
    if s.ai_calls > MAX_AI_CALLS:
        raise Refused(429, f"AI 호출은 한 번 실행에 {MAX_AI_CALLS}번까지예요.")
    schema = p.get("schema")
    if schema is not None and not isinstance(schema, dict):
        raise Refused(400, "schema가 올바르지 않아요.")
    return s.ctx._ask(_str(p, "task", 2000), _str(p, "text", 40_000), schema)


def _notify(s: Session, p: dict) -> None:
    if s.test:
        raise Refused(400, "시험 실행은 알림을 보내지 않아요.")
    s.pushes += 1
    if s.pushes > MAX_NOTIFICATIONS:
        raise Refused(429, f"알림은 한 번 실행에 {MAX_NOTIFICATIONS}개까지예요.")
    url = p.get("url")
    s.ctx._push({"title": _str(p, "title", 80), "body": str(p.get("body") or "")[:300],
                 "url": url if isinstance(url, str) and url.startswith("/") else None})


def _account(s: Session, p: dict) -> dict:
    return s.ctx.account(_str(p, "key", 60))  # AccountMissing in a test run or when there are none


OPS = {
    "records.list": lambda s, p: s.ctx.records(_str(p, "coll")),
    "records.add": lambda s, p: s.ctx._records.add(_str(p, "coll"), _values(p)),
    "records.update": lambda s, p: s.ctx._records.update({"id": _id(p)}, _values(p)),
    "records.remove": lambda s, p: s.ctx._records.remove(_id(p)),
    "records.set": lambda s, p: s.ctx._records.set_single(_str(p, "coll"), _values(p)),
    "ai": _ai,
    "notify": _notify,
    "account": _account,
}


def answer(session: Session, op: str, payload: Any) -> Any:
    """The value of one call, or Refused."""
    handler = OPS.get(op)
    if handler is None:
        raise Refused(404, "그런 기능은 없어요.")
    if not isinstance(payload, dict):
        raise Refused(400, "요청 내용이 올바르지 않아요.")
    from life.tools.appkit.spec import SpecError

    with session.lock:
        try:
            return handler(session, payload)
        except AccountMissing as exc:
            raise Refused(404, str(exc), "account") from None
        except (ToolkitError, SpecError, ValueError, KeyError) as exc:
            raise Refused(400, str(exc) or "요청을 처리하지 못했어요.") from None
