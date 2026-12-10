"""Running one function of an app's code: `execute` (life's process and an app's container both use it),
and the container's entry, `python -m life_app.run`: the request JSON comes on stdin, the answer is the
last line of stdout, after ANSWER. docs/impl/21-tools-toolkit.md

The request names the app, the member, the function, its kind (job: f(ctx), action: f(ctx, args)),
the code file, the folder, test or not. The answer: {ok, result, error, traceback, logs, notifications,
records, seconds}."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import sys
import time
import traceback
import types
from pathlib import Path
from typing import Callable

ANSWER = "\x1elife-answer "


class _ToLog:
    """What the code prints goes to the run's log, line by line."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.buf = ""

    def write(self, text: str) -> int:
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.ctx.log(line)
        return len(text)

    def flush(self) -> None:
        if self.buf.strip():
            self.ctx.log(self.buf)
        self.buf = ""


def _json_safe(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def old_names() -> None:
    """Where life itself is not there (an app's container), the names older app code imports from
    (`from life.toolkit import AccountMissing`) point at this package."""
    if importlib.util.find_spec("life") is not None:
        return  # life is here: its own names stand
    import life_app

    package = types.ModuleType("life")
    package.__path__ = []
    sys.modules.setdefault("life", package)
    for name in ("life.toolkit", "life.tools", "life.tools.toolkit"):
        sys.modules.setdefault(name, life_app)


def execute(req: dict, make_ctx: Callable[[dict], object]) -> dict:
    """Run the request's function with the ctx `make_ctx(req)` gives; never raises for the code's faults."""
    from life_app.errors import ToolkitError

    started = time.monotonic()
    out: dict = {"ok": False, "result": None, "error": None, "logs": [], "notifications": [], "records": None}
    ctx = None
    try:
        ctx = make_ctx(req)
        spec = importlib.util.spec_from_file_location(f"life_app_{req['app'].get('id') or 'test'}", req["code_path"])
        module = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(_ToLog(ctx)):
            spec.loader.exec_module(module)
            func = getattr(module, req["func"], None)
            if not callable(func):
                raise ToolkitError(f"앱 코드에 '{req['func']}' 함수가 없어요.")
            result = func(ctx, req.get("args") or {}) if req["kind"] == "action" else func(ctx)
            sys.stdout.flush()
        out["result"] = _json_safe(result)
        out["ok"] = True
    except Exception as exc:  # noqa: BLE001 - every failure goes back as text
        detail = "".join(traceback.format_exception(exc)[-6:])
        out["error"] = f"{exc.__class__.__name__}: {exc}"[:500]
        out["traceback"] = detail[-3000:]
        if ctx is not None:
            ctx.log(f"오류: {out['error']}")
    finally:
        if ctx is not None:
            out["logs"] = ctx.logs[-200:]
            out["notifications"] = ctx.notifications
            try:
                out["records"] = ctx.dump_records()
            finally:
                ctx.close()
        out["seconds"] = round(time.monotonic() - started, 2)
    return out


def main() -> int:
    """The container's entry: LIFE_API and LIFE_RUN_TOKEN in the environment, the request on stdin."""
    import os

    from life_app.remote import Api, Ctx

    old_names()
    req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    api = Api(os.environ["LIFE_API"], os.environ["LIFE_RUN_TOKEN"])
    out = execute(req, lambda r: Ctx(app=r["app"], member_id=r["member_id"], folder=Path(r["folder"]),
                                     test=bool(r["test"]), api=api))
    sys.stdout.write(ANSWER + json.dumps(out, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
