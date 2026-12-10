"""The app's server code (app.py): written by the model, test-run, and handed back with what failed.
docs/impl/42-assistant-builder.md

One call (`build_code`, mid) writes the whole file. Every job and action of the spec is then run as
a test (life.tools.appkit.runner: its own process, records in memory from the starter records, no
pushes); what failed goes back into the next call, up to CODE_TRIES times. The last code is kept
even when a test still fails: the member sees which ones and decides.
"""

from __future__ import annotations

import json
import logging

from life.assistant.builder import material, stages
from life.core import config
from life.core.db import conn as db_conn
from life.core.db import util as db_util
from life.core.llm import cancel
from life.core.llm.provider import LLMProvider, load_schema, render_prompt
from life.tools.appkit import code as app_code
from life.tools.appkit import runner

log = logging.getLogger("life.pipeline")

CODE_TRIES = 3  # write the app's code, test-run it, hand the failures back
TEST_LOG_LINES = 15
CODE_IN_PROMPT_CHARS = 60_000


def run_summary(key: str, kind: str, label: str, result: dict) -> dict:
    """One test run as the turn keeps it and the page shows it."""
    records = result.get("records") or {}
    return {"key": key, "kind": kind, "label": label, "ok": bool(result.get("ok")), "error": result.get("error"),
            "seconds": result.get("seconds"),
            "notifications": [n.get("title") for n in result.get("notifications") or []][:5],
            "records": {k: len(v) for k, v in records.items()},
            "result": json.dumps(result.get("result"), ensure_ascii=False, default=str)[:300]
            if result.get("result") is not None else None,
            "logs": (result.get("logs") or [])[-TEST_LOG_LINES:]}


def problem_text(tests: list[dict], results: list[dict]) -> str:
    """What failed, for the next call: the error, the end of the traceback, the last log lines."""
    lines = []
    for t, r in zip(tests, results):
        if t["ok"]:
            continue
        lines.append(f"## {t['kind']} {t['key']} 실패: {t['error']}")
        if r.get("traceback"):
            lines.append(r["traceback"][-1500:])
        lines += t["logs"]
    return "\n".join(lines)


def test_runs(member: int, spec: dict, code: str, seed: list[dict]) -> tuple[list[dict], list[dict]]:
    """Every job and action of the spec run once as a test (records in memory from the seed, no pushes,
    no accounts): (run_summary per run, the runs as the runner gave them)."""
    target = {"name": spec["name"], "spec": spec}
    tests, results = [], []
    for job in spec.get("jobs") or []:
        r = runner.run(target, job["key"], member_id=member, test=True, code=code, seed=seed)
        results.append(r)
        tests.append(run_summary(job["key"], "자동 작업", job["label"], r))
        cancel.check()
    for action in spec.get("actions") or []:
        r = runner.run(target, action["key"], member_id=member, args={}, test=True, code=code, seed=seed)
        results.append(r)
        tests.append(run_summary(action["key"], "기능", action["label"], r))
        cancel.check()
    return tests, results


def write(me_conn, request: str, spec: dict, code_brief: str, seed: list[dict], app: dict | None, history: str,
          provider: LLMProvider, *, progress: stages.Progress = stages.quiet) -> dict:
    """The app's code: written (build_code), test-run (every job and action, records in memory from
    the seed, no pushes) and handed back with the failures, up to CODE_TRIES times.
    {code, tests, error, tries}."""
    current = app_code.read_code(app["id"]) if app else None
    member = db_util.member_of(me_conn) or db_conn.OWNER_ID
    problem, code, tests = "없음", None, []
    for attempt in range(1, CODE_TRIES + 1):
        prompt = render_prompt(
            "build_code", today=config.today_local().isoformat(), request=request, history=history,
            spec=json.dumps(spec, ensure_ascii=False, indent=1), code_brief=code_brief or "없음",
            seed_sample=material.data_sample(seed, []), toolkit=material.toolkit_text(),
            current_code=(code or current or "없음")[:CODE_IN_PROMPT_CHARS], problem=problem)
        code = (provider.run("build_code", prompt, schema=load_schema("build_code"), tier="normal").data.get("code") or "")
        cancel.check()
        try:
            compile(code, "app.py", "exec")
        except SyntaxError as exc:
            problem = f"파이썬 문법 오류: {exc}"
            tests = [{"key": "app.py", "kind": "코드", "label": "코드", "ok": False, "error": problem,
                      "notifications": [], "records": {}, "result": None, "logs": [], "seconds": 0}]
            progress(stages.PROGRESS_CODE_FIX)
            continue
        tests, results = test_runs(member, spec, code, seed)
        if all(t["ok"] for t in tests):
            return {"code": code, "tests": tests, "error": None, "tries": attempt}
        problem = problem_text(tests, results)
        log.info("build: code attempt %d failed: %s", attempt, problem[:300])
        progress(stages.PROGRESS_CODE_FIX)
    failed = [t for t in tests if not t["ok"]]
    return {"code": code, "tests": tests, "tries": CODE_TRIES,
            "error": "시험 실행에서 다 되지 않았어요: " + ", ".join(f"{t['label']} ({t['error']})" for t in failed)[:400]}
