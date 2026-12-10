"""Trying an app's code where it is being written (the app-making container), before life's own test runs.

    python -m life_app.trial <function> [--args '{"k": 1}'] [--seed seed.json] [--spec spec.json]

Runs one job (f(ctx)) or action (f(ctx, args)) of ./app.py as a test run: records in memory starting
from the seed, notifications collected, no accounts, no AI (life's own test run has those). Prints
the run as JSON: {ok, result, error, traceback, logs, notifications, records, seconds}. Nothing here is
checked against the spec: life checks every record when it runs the code itself."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from life_app.base import BaseCtx
from life_app.errors import ToolkitError
from life_app.run import execute, old_names


class _Memory:
    def __init__(self, spec: dict, seed: list[dict]):
        singles = {c.get("key") for c in spec.get("collections") or [] if c.get("single")}
        self.singles = singles
        self.rows: list[dict] = []
        for s in seed:
            self._new(s.get("collection") or "main", dict(s.get("values") or {}))

    def _new(self, coll: str, values: dict) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        row = {"id": max([r["id"] for r in self.rows] or [0]) + 1, "collection": coll, "values": values,
               "created_at": now, "updated_at": now}
        self.rows.append(row)
        return json.loads(json.dumps(row))

    def list(self, coll: str) -> list[dict]:
        return [json.loads(json.dumps(r)) for r in reversed(self.rows) if r["collection"] == coll]

    def add(self, coll: str, values: dict) -> dict:
        if coll in self.singles:
            return self.set_single(coll, values)
        return self._new(coll, dict(values))

    def update(self, record: dict, values: dict) -> dict:
        row = next((r for r in self.rows if r["id"] == record["id"]), None)
        if row is None:
            raise ToolkitError("기록을 찾지 못했어요.")
        row["values"] = {k: v for k, v in {**row["values"], **values}.items() if v is not None}
        row["updated_at"] = datetime.now().isoformat(timespec="seconds")
        return json.loads(json.dumps(row))

    def remove(self, record_id: int) -> None:
        self.rows = [r for r in self.rows if r["id"] != record_id]

    def set_single(self, coll: str, values: dict) -> dict:
        row = next((r for r in self.rows if r["collection"] == coll), None)
        return self._new(coll, dict(values)) if row is None else self.update(row, values)

    def close(self) -> None:
        pass

    def dump(self) -> dict:
        out: dict[str, list] = {}
        for r in self.rows:
            out.setdefault(r["collection"], []).append(r["values"])
        return out


class TrialCtx(BaseCtx):
    def __init__(self, *, app: dict, folder: Path, seed: list[dict]):
        super().__init__(app=app, member_id=0, folder=folder, test=True)
        self._records = _Memory(app["spec"], seed)

    def _ask(self, task: str, text: str, schema: dict | None) -> Any:
        raise ToolkitError("여기서는 AI를 부르지 않아요. life의 시험 실행에서 확인해요.")

    def _push(self, note: dict) -> None:  # a test run never pushes
        pass

    def _account_values(self, key: str) -> dict | None:
        return None


def _load(path: str, default):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m life_app.trial")
    parser.add_argument("func")
    parser.add_argument("--args", default="{}")
    parser.add_argument("--seed", default="seed.json")
    parser.add_argument("--spec", default="spec.json")
    parser.add_argument("--code", default="app.py")
    a = parser.parse_args(argv)
    old_names()
    spec = _load(a.spec, {})
    seed = _load(a.seed, [])
    kind = "action" if any(x.get("key") == a.func for x in spec.get("actions") or []) else "job"
    folder = Path(".trial")
    req = {"app": {"id": None, "name": spec.get("name") or "시험", "spec": spec}, "member_id": 0, "func": a.func,
           "kind": kind, "args": json.loads(a.args), "test": True, "code_path": str(Path(a.code).resolve()),
           "folder": str(folder)}
    out = execute(req, lambda r: TrialCtx(app=r["app"], folder=folder, seed=seed))
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
