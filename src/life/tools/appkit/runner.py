"""Runs a function of an app's code in its own process (life.tools.toolkit.run) and waits for it.

A real run uses the app's folder and records; a test run (the build agent's, before the app
exists) gets a temporary folder, the code given, records in memory from the seed, and collects
notifications instead of sending them.

The module also knows which apps' code is running in this process, so that an app is not removed
for good under a run (`closed`).

docs/impl/22-tools-appkit.md "Server code"."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import life
from life.core import config
from life.tools.appkit import code as app_code
from life.tools.appkit import spec as app_spec

DEFAULT_TIMEOUT = app_spec.JOB_TIMEOUT
ACTION_TIMEOUT = 60
GONE = "그 앱을 찾을 수 없어요."

_lock = threading.Lock()
_running: dict[int, int] = {}  # app id -> its real runs in flight (in this process)
_closed: set[int] = set()      # apps being removed for good: no run of theirs starts


class Running(Exception):
    """The app's code is running now."""


@contextmanager
def closed(app_id: int):
    """Around removing an app for good: raises Running when its code is running, and until the block
    ends no run of it starts (`run` answers that the app is not there)."""
    with _lock:
        if _running.get(app_id):
            raise Running(app_id)
        _closed.add(app_id)
    try:
        yield
    finally:
        with _lock:
            _closed.discard(app_id)


@contextmanager
def _in_flight(app_id: int):
    """Counts a real run of the app while the block lasts. Yields False, counting nothing, for a closed app."""
    with _lock:
        counted = app_id not in _closed
        if counted:
            _running[app_id] = _running.get(app_id, 0) + 1
    try:
        yield counted
    finally:
        if counted:
            with _lock:
                left = _running[app_id] - 1
                if left:
                    _running[app_id] = left
                else:
                    del _running[app_id]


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


def failed(error: str, **more) -> dict:
    """The answer for a run that did not start or did not finish."""
    return {"ok": False, "error": error, "logs": [], "notifications": [], "records": None, "result": None,
            "seconds": 0, **more}


def run(app: dict, func: str, *, member_id: int, args: dict | None = None, test: bool = False,
        code: str | None = None, seed: list[dict] | None = None, timeout: int | None = None) -> dict:
    """{ok, result, error, logs, notifications, records, seconds}; never raises for the code's faults."""
    kind = kind_of(app["spec"], func)
    if kind is None:
        return failed(f"'{func}'는 이 앱의 기능이 아니에요.")
    if timeout is None:
        job = next((j for j in app["spec"].get("jobs") or [] if j["key"] == func), None)
        timeout = job["timeout"] if job else ACTION_TIMEOUT
    request = {"app": {"id": app.get("id"), "name": app["name"] if "name" in app else app["spec"]["name"],
                       "spec": app["spec"]},
               "member_id": member_id, "func": func, "kind": kind, "args": args or {}, "test": test,
               "seed": seed or []}
    if test:
        tmp = Path(tempfile.mkdtemp(prefix="app-test-", dir=config.work_dir()))
        try:
            (tmp / "app.py").write_text(code or "", encoding="utf-8")
            return _process(request, tmp, timeout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    with _in_flight(app["id"]) as counted:
        if not counted:
            return failed(GONE)
        if not (app_code.app_dir(app["id"], make=False) / "app.py").exists():
            return failed("앱 코드가 아직 없어요.")
        return _process(request, app_code.app_dir(app["id"]), timeout)


def _process(request: dict, folder: Path, timeout: int) -> dict:
    """Start the process in the folder (whose app.py is the code) and read its answer."""
    request = {**request, "code_path": str(folder / "app.py"), "folder": str(folder)}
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
            return failed(f"{timeout}초 안에 끝나지 않았어요.", seconds=round(time.monotonic() - started, 2))
        out_path = Path(req_path + ".out.json")
        if not out_path.exists():
            tail = (proc.stderr or b"").decode("utf-8", "replace")[-1500:]
            return failed("앱 코드가 답 없이 끝났어요.", traceback=tail,
                          seconds=round(time.monotonic() - started, 2))
        return json.loads(out_path.read_text(encoding="utf-8"))
    finally:
        for p in (Path(req_path), Path(req_path + ".out.json")):
            p.unlink(missing_ok=True)
