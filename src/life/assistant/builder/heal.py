"""An app that fixes itself: a scheduled job stopped (three failures in a row), so Claude Code looks at it.
docs/impl/42-assistant-builder.md section 11

The app kit publishes "app.job_stopped" (life.tools.appkit.jobs); `start` listens for it. In a thread
of its own, when Claude Code can run and the app has not been tried too often today: a draft of the
app as it is, the app's own session resumed (or a new one) with the failures and their logs, life's
check (session.check, with its fix loop), and only when everything passes and no collection or field
is dropped: the new version is saved (a commit "스스로 고침"), the job runs once for real, and the
owner hears "고쳤어요" (the app's 바로 전으로 되돌리기 takes it back). When the fix does not pass, or the
real run still fails, the app stays as it was (or goes back) and the owner hears that it could not
be fixed."""

from __future__ import annotations

import json
import logging
import threading
from datetime import date

from life.assistant.builder import engine, session
from life.core import events
from life.core.db import conn as db_conn
from life.tools.appkit import code as app_code
from life.tools.appkit import jobs as app_jobs
from life.tools.appkit import repo as app_repo

log = logging.getLogger("life.builder.heal")

MAX_PER_DAY = 2  # tries per app per day
HEAL_FILE = "heal.json"  # in the app's folder: {date: tries}
RUNS_SHOWN = 3
LOG_CHARS = 3000

PROMPT = """앱 '{name}'의 자동 작업 '{label}'({key})이 세 번 이어서 실패해서 멈췄어요. 고쳐 주세요.

최근 실패:
{runs}

사이트가 바뀌었을 수 있어요. 실제 사이트를 열어 지금 모양을 확인하고 app.py를 고친 뒤,
python -m life_app.trial {key}로 실제로 값이 뽑히는지 확인해 주세요. spec.json의 묶음·칸 key는 바꾸지 말고,
화면(screen.html)은 꼭 필요할 때만 고쳐요. 끝나면 무엇이 문제였고 무엇을 고쳤는지 두세 문장으로 말해 주세요."""

FIXED = "{name}: '{label}'을 고쳤어요"
FIXED_BODY = "{why}\n이상하면 앱에서 '바로 전으로 되돌리기'를 눌러 주세요."
NOT_FIXED = "{name}: '{label}'을 고치지 못했어요"
NOT_FIXED_BODY = "스스로 고쳐 보려 했지만 안 됐어요. 채팅에서 \"{name} 고쳐줘\"라고 말해 주세요."


def _tries_today(app_id: int, add: bool = False) -> int:
    path = app_code.app_dir(app_id) / HEAL_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    today = date.today().isoformat()
    n = int(data.get(today) or 0)
    if add:
        path.write_text(json.dumps({today: n + 1}), encoding="utf-8")
    return n


def _runs_text(app_id: int, job_key: str) -> str:
    family = db_conn.connect_family()
    try:
        runs = app_repo.list_job_runs(family, app_id, job_key, limit=RUNS_SHOWN)
    finally:
        family.close()
    lines = []
    for r in runs:
        lines.append(f"## {r.get('started_at') or ''} 실패: {r.get('error') or ''}")
        lines.append((r.get("log_tail") or "")[-LOG_CHARS:])
    return "\n".join(lines) or "기록 없음"


def _push(member_id: int, app: dict, title: str, body: str) -> None:
    from life.core.push import clip, send_push

    conn = db_conn.connect_member(member_id)
    try:
        send_push(conn, {"title": title, "body": clip(body, 160), "url": f"/apps/{app['id']}",
                         "tag": f"app-{app['id']}-heal"})
    except Exception as exc:  # noqa: BLE001
        log.warning("heal: push failed: %s", exc)
    finally:
        conn.close()


def heal(app_id: int, job_key: str, member_id: int) -> str:
    """Try to fix an app whose job stopped. What happened: fixed | not_fixed | skipped."""
    conn = db_conn.connect_member(member_id)
    try:
        app = app_repo.get_app(conn, app_id)
        if app is None or app["status"] != "active" or not engine.use_engine():
            return "skipped"
        if _tries_today(app_id) >= MAX_PER_DAY:
            log.info("heal: app %s tried enough today", app_id)
            return "skipped"
        _tries_today(app_id, add=True)
        job = next((j for j in app["spec"].get("jobs") or [] if j["key"] == job_key), None)
        label = job["label"] if job else job_key
        words = {"name": app["name"], "label": label}
        prompt = PROMPT.format(name=app["name"], label=label, key=job_key, runs=_runs_text(app_id, job_key))
        done = session.change(conn, app, prompt, request=f"'{label}' 고치기")
        build = done.get("build")
        if (build is None or build.get("code_error") or build.get("screen_error") or build.get("dropped")
                or not build.get("code")):
            log.info("heal: app %s not fixed: %s", app_id, done.get("error") or (build or {}).get("code_error"))
            _push(member_id, app, NOT_FIXED.format(**words), NOT_FIXED_BODY.format(**words))
            return "not_fixed"
        app_repo.update_app(conn, app_id, build["spec"], build["screen"])
        app_code.save(app_id, code=build["code"], spec=build["spec"], screen=build["screen"],
                      message=f"스스로 고침: {label}")
        session.remember(app_id, build)
        fresh = app_repo.get_app(conn, app_id)
        result = app_jobs.run_job(fresh, job_key, member_id)
        if not result.get("ok"):  # the real site still says no: back to how it was
            app_repo.undo_app_spec(conn, app_id)
            before = app_code.file_at(app_id, "HEAD~1", "app.py")
            back = app_repo.get_app(conn, app_id)
            app_code.save(app_id, code=before, spec=back["spec"], screen=back.get("screen_html"),
                          message=f"되돌림: {label} 실제 실행 실패")
            _push(member_id, app, NOT_FIXED.format(**words), NOT_FIXED_BODY.format(**words))
            return "not_fixed"
        why = (build.get("report") or "").strip() or "다시 돌아요."
        _push(member_id, app, FIXED.format(**words), FIXED_BODY.format(why=why[:120]))
        return "fixed"
    finally:
        conn.close()


def _on_stopped(event: events.Event) -> None:
    data = event.data or {}
    if event.member_id is None or not data.get("app_id") or not data.get("job"):
        return
    threading.Thread(target=_safe, args=(data["app_id"], data["job"], event.member_id),
                     name=f"life-heal-{data['app_id']}", daemon=True).start()


def _safe(app_id: int, job_key: str, member_id: int) -> None:
    try:
        heal(app_id, job_key, member_id)
    except Exception:  # noqa: BLE001 - a fix that fails leaves the app as it was
        log.exception("heal: app %s failed", app_id)


_stop = None


def start() -> None:
    """Listen for stopped jobs (a worker of the chat's front door)."""
    global _stop
    if _stop is None:
        _stop = events.on("app.job_stopped", _on_stopped)
