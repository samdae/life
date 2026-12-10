"""The runs of the daily job (table runs in the family's database): started, finished, still going.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

import json
import os
import sys

from life.core.config import now_iso
from life.core.db.util import ago as _ago, dumps as _dumps, member_of, row as _row  # noqa: F401


# --- runs ------------------------------------------------------------------------------------


def _pid_alive(pid: int) -> bool:
    """Whether a process with this id exists. Never signals it: on Windows os.kill would end it."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p  # a handle is pointer-sized
        kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
        kernel32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists, it is just not ours
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:  # pragma: no cover - the app runs on Windows
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_run(conn, job: str) -> int:
    # The process id lets has_running_run tell a run that is going from one that died.
    cur = conn.execute(
        "INSERT INTO runs (job, status, started_at, stats_json) VALUES (?, 'running', ?, ?)",
        (job, now_iso(), _dumps({"pid": os.getpid()})))
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id: int, *, status: str, stats: dict | None = None,
               error: str | None = None) -> None:
    conn.execute("UPDATE runs SET status=?, finished_at=?, stats_json=?, error=? WHERE id=?",
                 (status, now_iso(), _dumps(stats or {}), error, run_id))
    conn.commit()


def list_runs(conn, *, limit: int = 20) -> list[dict]:
    rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [_row(r, json_cols=("stats_json",)) for r in rows]


def has_running_run(conn, job: str, *, max_age_hours: int = 6) -> bool:
    rows = conn.execute(
        "SELECT id, stats_json FROM runs WHERE job=? AND status='running' AND started_at>=?"
        " ORDER BY id", (job, _ago(hours=max_age_hours))).fetchall()
    for row in rows:
        try:
            pid = json.loads(row["stats_json"] or "{}").get("pid")
        except ValueError:
            pid = None
        if isinstance(pid, int) and not _pid_alive(pid):
            # The process that owned this run is gone (killed, crashed, the PC went down).
            conn.execute("UPDATE runs SET status='error', finished_at=?, error=? WHERE id=?",
                         (now_iso(), "실행이 중간에 끊겼습니다.", row["id"]))
            conn.commit()
            continue
        return True
    return False
