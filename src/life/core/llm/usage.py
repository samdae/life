"""LLM token usage log. See docs/impl/11-core-llm.md section 4.

Every model run appends one JSON line to logs_dir()/llm-usage.jsonl. Budgets read it to stop a
run when the day's token cap is reached, and `life status` and the settings page show it.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date, timedelta

from life.core import config

log = logging.getLogger("life.llm.usage")

FILE_NAME = "llm-usage.jsonl"
FIELDS = ("input", "cached", "output", "reasoning")


def _path():
    return config.logs_dir() / FILE_NAME


def record(*, task: str, tier: str, model: str, seconds: float, usage: dict | None, ok: bool,
           usd: float | None = None) -> None:
    """Append one run. `usage` has input/cached/output/reasoning token counts (None when unknown).
    `usd`: what the run cost, for providers billed per token (the Claude API)."""
    usage = usage or {}
    row = {
        "at": config.now_iso(),
        "day": config.today_local().isoformat(),
        "task": task,
        "tier": tier,
        "model": model,
        "seconds": round(seconds, 1),
        "ok": ok,
        **{k: int(usage.get(k) or 0) for k in FIELDS},
    }
    if usd is not None:
        row["usd"] = round(usd, 6)
    try:
        with open(_path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        log.warning("could not write the usage log")


def entries(*, since: date | None = None) -> list[dict]:
    path = _path()
    if not path.is_file():
        return []
    out = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if since is not None and str(row.get("day", "")) < since.isoformat():
            continue
        out.append(row)
    return out


def total(row: dict) -> int:
    """Tokens a run counts for: everything sent plus everything written."""
    return int(row.get("input") or 0) + int(row.get("output") or 0)


def tokens_today(day: date | None = None) -> int:
    day = day or config.today_local()
    return sum(total(r) for r in entries(since=day) if r.get("day") == day.isoformat())


def tokens_since(day: date) -> int:
    """Tokens of `day` and every later day: what a run that started on `day` has seen so far,
    also after midnight."""
    return sum(total(r) for r in entries(since=day))


def provider_of(model: object) -> str:
    """'claude' for the Claude API's models, 'gemini' for Gemini's (Antigravity CLI), 'codex' for
    everything else (the Codex CLI's)."""
    name = str(model or "")
    return "claude" if name.startswith("claude") else "gemini" if name.startswith("gemini") else "codex"


PERIODS = (("오늘", 0), ("최근 7일", 6), ("이번 달", None))


def summary(*, today: date | None = None) -> list[dict]:
    """설정 > 모델 사용량: per provider (codex, claude, gemini) the calls, tokens and cost of today, the
    last 7 days and this month. [{key, periods: [{label, calls, tokens, usd}], models}]"""
    today = today or config.today_local()
    starts = [(label, today.replace(day=1) if back is None else today - timedelta(days=back))
              for label, back in PERIODS]
    rows = entries(since=min(start for _, start in starts))
    out = []
    for key in ("codex", "claude", "gemini"):
        mine = [r for r in rows if provider_of(r.get("model")) == key]
        if key == "gemini" and not mine:
            continue
        periods = []
        for label, start in starts:
            chosen = [r for r in mine if str(r.get("day", "")) >= start.isoformat()]
            usd = 0.0
            for r in chosen:
                try:
                    usd += float(r.get("usd") or 0)
                except (TypeError, ValueError):
                    pass
            periods.append({"label": label, "calls": len(chosen), "tokens": sum(total(r) for r in chosen),
                            "usd": usd})
        out.append({"key": key, "periods": periods, "models": sorted({str(r.get("model")) for r in mine})})
    return out


def by_day(days: int = 7, *, today: date | None = None) -> list[dict]:
    """[{day, calls, input, cached, output, reasoning, total, usd}] for the last `days` days,
    newest first. `usd` sums the runs that carry a cost."""
    today = today or config.today_local()
    since = today - timedelta(days=days - 1)
    acc: dict[str, dict] = defaultdict(lambda: {"calls": 0, **{k: 0 for k in FIELDS}, "total": 0, "usd": 0.0})
    for row in entries(since=since):
        d = acc[str(row.get("day"))]
        d["calls"] += 1
        for k in FIELDS:
            d[k] += int(row.get(k) or 0)
        d["total"] += total(row)
        try:
            d["usd"] += float(row.get("usd") or 0)
        except (TypeError, ValueError):
            pass
    return [{"day": day, **acc[day]} for day in sorted(acc, reverse=True)]
