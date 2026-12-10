"""The daily run. See docs/IMPLEMENTATION.md section 8.7.

collect, parse and extract run once for the family. point, match, brief and push run for each
member whose own part of the profile is filled to fields.BENEFIT_MIN_SHARE (DESIGN 4 "가족"), on
that member's connection, with an equal share of what is left of the run's budget.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Sequence

from life.core import config
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core import push
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core.llm.provider import Budget, LLMProvider, get_provider
from life.apps.benefits.pipeline import brief, extract, lifecycle, match, point
from life.core.profile import fields

log = logging.getLogger("life.pipeline")

ALL_STEPS = ("collect", "parse", "extract", "point", "match", "brief", "push")
MEMBER_STEPS = ("point", "match", "brief", "push")
_LLM_STEPS = ("extract", "point", "match")
_NOT_AVAILABLE = {"skipped": "not_available"}
# Extraction may use at most this share of the run's calls and of the tokens left today when
# judging follows in the same run. Otherwise a day with a lot to read would end without a single
# verdict.
EXTRACT_SHARE = 0.5


class _Ctx:
    def __init__(self, policy, me, budget: Budget, provider_factory, steps: Sequence[str],
                 profiles: list[dict] | None = None):
        self.policy = policy
        self.me = me
        self.budget = budget
        self.steps = tuple(steps)
        self.profiles = profiles or []
        self._factory = provider_factory
        self._provider = None
        self.stopped: str | None = None

    @property
    def provider(self) -> LLMProvider:
        if self._provider is None:
            self._provider = self._factory()
        return self._provider


def _step_collect(ctx: _Ctx) -> dict:
    try:
        from life.apps.benefits.collect.run import collect_all
        from life.apps.benefits.collect.sources import seed_sources
    except ImportError:
        return dict(_NOT_AVAILABLE)
    seed_sources(ctx.policy)
    return collect_all(ctx.policy)


def _step_parse(ctx: _Ctx) -> dict:
    try:
        from life.apps.benefits.collect.parse import parse_pending
    except ImportError:
        return dict(_NOT_AVAILABLE)
    return parse_pending(ctx.policy)


def _step_extract(ctx: _Ctx) -> dict:
    budget = ctx.budget
    if "match" in ctx.steps:
        cap = max(1, int(ctx.budget.max_calls * EXTRACT_SHARE))
        left = ctx.budget.tokens_left
        tokens = None if left is None else int(left * EXTRACT_SHARE)
        budget = Budget(min(cap, ctx.budget.remaining), max_tokens=tokens)
    try:
        result = extract.extract_pending(ctx.policy, ctx.provider, budget=budget,
                                         profiles=[p for p in ctx.profiles if p] or None)
    finally:
        if budget is not ctx.budget:
            ctx.budget.used += budget.used
    ctx.stopped = result.get("stopped") or ctx.stopped
    return result


def _step_point(ctx: _Ctx) -> dict:
    text = point.ensure_point(ctx.me, ctx.provider, budget=ctx.budget)
    return {"chars": len(text)}


def _step_match(ctx: _Ctx) -> dict:
    lifecycle.refresh_item_statuses(ctx.policy)
    result = match.match_all(ctx.policy, ctx.me, ctx.provider, budget=ctx.budget)
    ctx.stopped = result.get("stopped") or ctx.stopped
    return result


def _step_brief(ctx: _Ctx) -> dict:
    lifecycle.refresh_item_statuses(ctx.policy)
    daily = brief.build_briefing(ctx.policy, ctx.me)
    result: dict[str, Any] = {"entries": daily["entry_count"], "notify_count": daily["notify_count"]}
    return result


def _step_push(ctx: _Ctx) -> dict:
    briefing = benefit_repo.get_briefing(ctx.me, day=config.today_local().isoformat(), kind="daily")
    if briefing is None or briefing["notify_count"] <= 0 or briefing.get("pushed_at"):
        return {"skipped": "nothing_to_send"}
    try:
        from life.core.push import send_briefing_push
    except ImportError:
        return dict(_NOT_AVAILABLE)
    # Before the morning push has gone, it carries the new benefits with the day's to-dos in one
    # push (life.assistant.briefing.remind); a run that ends later, or at night, pushes on its own.
    from life.assistant.briefing import remind

    now = datetime.now(config.TZ)
    if now.hour < remind.QUIET_FROM_HOUR and not remind.morning_sent(ctx.me, now):
        return {"skipped": "left_to_morning_push"}
    if not push.list_subscriptions(ctx.me):
        return {"skipped": "no_subscriptions"}
    result = send_briefing_push(ctx.me, briefing)
    sent = result.get("sent", 0) if isinstance(result, dict) else 0
    failed = result.get("failed", 0) if isinstance(result, dict) else 0
    if sent > 0 or not failed:
        benefit_repo.mark_briefing_pushed(ctx.me, briefing["id"])
    return dict(result) if isinstance(result, dict) else {}


_STEP_FUNCS = {"collect": _step_collect, "parse": _step_parse, "extract": _step_extract,
               "point": _step_point, "match": _step_match, "brief": _step_brief,
               "push": _step_push}


def ready(profile: dict) -> bool:
    """Whether benefits are searched for a member with this profile (the 30% rule)."""
    return fields.completeness(profile)["enough"]


def ready_members(family_conn) -> list[dict]:
    """The active members whose benefits are searched, each with their profile."""
    out = []
    for m in family_repo.list_members(family_conn):
        conn = db_conn.connect_member(m["id"])
        try:
            profile = profile_repo.get_profile(conn)
        finally:
            conn.close()
        if ready(profile):
            out.append({**m, "profile": profile})
    return out


def run_daily(*, steps: Sequence[str] = ALL_STEPS, provider: LLMProvider | None = None,
              max_llm_calls: int | None = None) -> dict:
    family = db_conn.connect_family()
    policy = None
    run_id = None
    try:
        if runs_repo.has_running_run(family, "daily"):
            return {"skipped": "already_running"}
        run_id = runs_repo.start_run(family, "daily")
        policy = db_conn.connect_policy()
        budget = Budget(max_llm_calls or config.settings().max_llm_calls_per_run)
        members = ready_members(family)
        ctx = _Ctx(policy, None, budget, lambda: provider or get_provider(), steps,
                   profiles=[m["profile"] for m in members])
        stats: dict[str, Any] = {"steps": {}, "errors": [], "stopped": None,
                                 "members": [m["name"] for m in members]}
        counts = {"attempted": 0, "failed": 0}

        def run_step(name: str, label: str | None = None) -> dict:
            # After a quota or LLM failure nothing else will work either. A budget stop is
            # different: extraction only used up its own share, so judging still runs.
            if name in _LLM_STEPS and ctx.stopped in ("quota", "llm_error"):
                return {"skipped": ctx.stopped}
            counts["attempted"] += 1
            try:
                return _STEP_FUNCS[name](ctx)
            except Exception as exc:  # a failing step must not stop the others
                log.exception("daily step %s failed%s", name, f" for {label}" if label else "")
                counts["failed"] += 1
                stats["errors"].append({"step": name, "error": str(exc), **({"member": label} if label else {})})
                return {"error": str(exc)}

        for name in ALL_STEPS:
            if name in steps and name not in MEMBER_STEPS:
                stats["steps"][name] = run_step(name)
        per_member = [s for s in ALL_STEPS if s in steps and s in MEMBER_STEPS]
        results: dict[str, dict[str, dict]] = {s: {} for s in per_member}
        for i, m in enumerate(members if per_member else []):
            # Each member gets an equal share of what is left (the last one whatever remains).
            left = len(members) - i
            tokens = budget.tokens_left
            share = Budget(budget.remaining // left if left > 1 else budget.remaining,
                           max_tokens=None if tokens is None else tokens // left)
            ctx.me, ctx.budget = db_conn.connect_member(m["id"]), share
            try:
                for name in per_member:
                    results[name][m["name"]] = run_step(name, m["name"])
            finally:
                ctx.me.close()
                ctx.me, ctx.budget = None, budget
                budget.used += share.used
        for name in per_member:
            if not members:
                stats["steps"][name] = {"skipped": "no_member_ready"}
            elif len(members) == 1:
                stats["steps"][name] = next(iter(results[name].values()))
            else:
                stats["steps"][name] = {"members": results[name]}
        attempted, failed = counts["attempted"], counts["failed"]
        unknown = [s for s in steps if s not in ALL_STEPS]
        if unknown:
            stats["unknown_steps"] = unknown
        stats["stopped"] = ctx.stopped
        stats["llm_calls"] = budget.used
        if attempted and failed == attempted:
            status = "error"
        elif failed or ctx.stopped:
            status = "partial"
        else:
            status = "ok"
        stats["status"] = status
        error = stats["errors"][0]["error"] if status == "error" else None
        runs_repo.finish_run(family, run_id, status=status, stats=stats, error=error)
        run_id = None
        return stats
    except BaseException as exc:
        if run_id is not None:
            runs_repo.finish_run(family, run_id, status="error", stats={}, error=str(exc))
        raise
    finally:
        if policy is not None:
            policy.close()
        family.close()
