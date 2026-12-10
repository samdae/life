"""Runs one function of an app's code in its own process: python -m life.tools.toolkit.run <request.json>.

The request (written by life.tools.appkit.runner) names the app, the member, the function, its kind (job:
f(ctx), action: f(ctx, args)), the code file, the folder, test or not, and the seed of a test run.
The answer goes to <request>.out.json: {ok, result, error, logs, notifications, records, seconds}.
docs/impl/21-tools-toolkit.md
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import sys
import time
import traceback
from pathlib import Path


class _ToLog:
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


def main(request_path: str) -> int:
    from life.tools.toolkit import Ctx, ToolkitError

    started = time.monotonic()
    req = json.loads(Path(request_path).read_text(encoding="utf-8"))
    out: dict = {"ok": False, "result": None, "error": None, "logs": [], "notifications": [], "records": None}
    ctx = None
    try:
        ctx = Ctx(app=req["app"], member_id=req["member_id"], folder=Path(req["folder"]), test=bool(req["test"]),
                  seed=req.get("seed"))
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
        Path(request_path + ".out.json").write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
