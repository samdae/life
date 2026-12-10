"""`python -m life_app.trial`: what Claude Code runs in the app-making container to try one function of
the draft's app.py (records in memory from seed.json, notifications collected, no AI, no accounts)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.assistant.builder.helpers import wedding_spec

SRC = Path(__file__).resolve().parents[3] / "src"
CODE = '''def check(ctx):
    ctx.store("tasks", {"title": "새 일", "status": "예정"}, key=("title",))
    ctx.notify("새 할 일", "하나 생겼어요")
    return len(ctx.records("tasks"))


def ask(ctx, args):
    return ctx.ai("요약", "글")
'''


def trial(folder: Path, *args: str) -> tuple[int, dict]:
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONIOENCODING": "utf-8"}
    out = subprocess.run([sys.executable, "-X", "utf8", "-m", "life_app.trial", *args], cwd=folder, env=env,
                         capture_output=True, timeout=60)
    return out.returncode, json.loads(out.stdout.decode("utf-8"))


def test_a_function_is_tried_on_the_seed_and_ai_is_not_there(tmp_path):
    spec = {**wedding_spec(), "jobs": [{"key": "check", "label": "확인", "every": "1d"}],
            "actions": [{"key": "ask", "label": "요약"}]}
    (tmp_path / "spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "seed.json").write_text(json.dumps([{"collection": "tasks", "values": {"title": "상견례"}}],
                                                   ensure_ascii=False), encoding="utf-8")
    (tmp_path / "app.py").write_text(CODE, encoding="utf-8")
    code, out = trial(tmp_path, "check")
    assert code == 0 and out["ok"] and out["result"] == 2
    assert [n["title"] for n in out["notifications"]] == ["새 할 일"]
    assert [r["title"] for r in out["records"]["tasks"]] == ["상견례", "새 일"]
    code, out = trial(tmp_path, "ask", "--args", "{}")
    assert code == 1 and "AI를 부르지 않아요" in out["error"]
