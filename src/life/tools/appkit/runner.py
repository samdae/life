"""Runs a function of an app's code in its own process (life.tools.toolkit.run) and waits for it.
See docs/APP_CONTAINER.md 4.1.

A real run uses the app's folder and records; a test run (the build agent's, before the app
exists) gets a temporary folder, the code given, records in memory from the seed, and collects
notifications instead of sending them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import life
from life.core import config
from life.tools.appkit import code as app_code
from life.tools.appkit import spec as app_spec

DEFAULT_TIMEOUT = app_spec.JOB_TIMEOUT
ACTION_TIMEOUT = 60


def _env() -> dict:
    env = dict(os.environ)
    src = str(Path(life.__file__).resolve().parent.parent)
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["LIFE_HOME"] = str(config.home())
    return env


def kind_of(spec: dict, func: str) -> str | None:
    if any(a["key"] == func for a in spec.get("actions") or []):
        return "action"
    if any(j["key"] == func for j in spec.get("jobs") or []):
        return "job"
    return None


def run(app: dict, func: str, *, member_id: int, args: dict | None = None, test: bool = False,
        code: str | None = None, seed: list[dict] | None = None, timeout: int | None = None) -> dict:
    """{ok, result, error, logs, notifications, records, seconds}; never raises for the code's faults."""
    kind = kind_of(app["spec"], func)
    if kind is None:
        return {"ok": False, "error": f"'{func}'는 이 앱의 기능이 아니에요.", "logs": [], "notifications": [],
                "records": None, "result": None, "seconds": 0}
    if timeout is None:
        job = next((j for j in app["spec"].get("jobs") or [] if j["key"] == func), None)
        timeout = job["timeout"] if job else ACTION_TIMEOUT
    tmp = None
    if test:
        tmp = Path(tempfile.mkdtemp(prefix="app-test-", dir=config.work_dir()))
        folder = tmp
        code_file = tmp / "app.py"
        code_file.write_text(code or "", encoding="utf-8")
    else:
        folder = app_code.app_dir(app["id"])
        code_file = folder / "app.py"
        if not code_file.exists():
            return {"ok": False, "error": "앱 코드가 아직 없어요.", "logs": [], "notifications": [], "records": None,
                    "result": None, "seconds": 0}
    request = {"app": {"id": app.get("id"), "name": app["name"] if "name" in app else app["spec"]["name"],
                       "spec": app["spec"]},
               "member_id": member_id, "func": func, "kind": kind, "args": args or {}, "test": test,
               "code_path": str(code_file), "folder": str(folder), "seed": seed or []}
    fd, req_path = tempfile.mkstemp(prefix="run-", suffix=".json", dir=config.work_dir())
    os.close(fd)
    Path(req_path).write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    started = time.monotonic()
    try:
        try:
            proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "life.tools.toolkit.run", req_path],
                                  cwd=str(folder), env=_env(), capture_output=True, timeout=timeout,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"{timeout}초 안에 끝나지 않았어요.", "logs": [], "notifications": [],
                    "records": None, "result": None, "seconds": round(time.monotonic() - started, 2)}
        out_path = Path(req_path + ".out.json")
        if not out_path.exists():
            tail = (proc.stderr or b"").decode("utf-8", "replace")[-1500:]
            return {"ok": False, "error": "앱 코드가 답 없이 끝났어요.", "traceback": tail, "logs": [],
                    "notifications": [], "records": None, "result": None,
                    "seconds": round(time.monotonic() - started, 2)}
        return json.loads(out_path.read_text(encoding="utf-8"))
    finally:
        for p in (Path(req_path), Path(req_path + ".out.json")):
            p.unlink(missing_ok=True)
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
