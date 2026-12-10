"""Condition evaluation against a profile. See docs/IMPLEMENTATION.md section 5."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Literal

from life.core.profile import fields

_VALUE_FREE_OPS = frozenset({"is_true", "is_false"})
_VALUE_OPS = frozenset({"eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "contains"})
_ISO_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


@dataclass
class EvalResult:
    result: Literal["pass", "fail", "unknown"]
    failed: list[dict] = field(default_factory=list)  # conditions that are definitely not met
    unknown_fields: list[str] = field(default_factory=list)  # keys that were needed but unknown
    skipped: int = 0  # conditions that could not be evaluated


class _Mismatch(Exception):
    """The profile value and the condition value cannot be compared."""


_MISSING = object()


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _as_set(values: list) -> set:
    try:
        return set(values)
    except TypeError as exc:
        raise _Mismatch from exc


def _equal(actual: Any, wanted: Any) -> bool:
    if isinstance(actual, list) and isinstance(wanted, list):
        return _as_set(actual) == _as_set(wanted)
    if isinstance(actual, bool) != isinstance(wanted, bool):
        raise _Mismatch
    return actual == wanted


def _order(actual: Any, wanted: Any) -> int:
    """-1, 0 or 1. Numbers compare numerically, ISO date strings as strings."""
    if _is_number(actual) and _is_number(wanted):
        return (actual > wanted) - (actual < wanted)
    if (
        isinstance(actual, str)
        and isinstance(wanted, str)
        and _ISO_RE.match(actual)
        and _ISO_RE.match(wanted)
    ):
        return (actual > wanted) - (actual < wanted)
    raise _Mismatch


def _apply(op: str, actual: Any, wanted: Any) -> bool:
    if op == "eq":
        return _equal(actual, wanted)
    if op == "ne":
        return not _equal(actual, wanted)
    if op == "lt":
        return _order(actual, wanted) < 0
    if op == "le":
        return _order(actual, wanted) <= 0
    if op == "gt":
        return _order(actual, wanted) > 0
    if op == "ge":
        return _order(actual, wanted) >= 0
    if op in ("in", "not_in"):
        if not isinstance(wanted, list):
            raise _Mismatch
        if isinstance(actual, list):
            hit = any(a in wanted for a in actual)
        elif isinstance(actual, dict):
            raise _Mismatch
        else:
            hit = actual in wanted
        return hit if op == "in" else not hit
    if op == "contains":
        if isinstance(actual, list):
            return wanted in actual
        if isinstance(actual, dict):
            raise _Mismatch
        return _equal(actual, wanted)
    if op in ("is_true", "is_false"):
        if not isinstance(actual, bool):
            raise _Mismatch
        return actual is (op == "is_true")
    raise _Mismatch


def _parse_value(raw: Any) -> Any:
    """Parse value_json; returns _MISSING when it is absent or not valid JSON."""
    if not isinstance(raw, str):
        return _MISSING
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return _MISSING


def evaluate_conditions(
    conditions: list[dict],
    profile: dict[str, Any],
    *,
    as_of: date,
    only_hard_verified: bool = True,
) -> EvalResult:
    full = fields.derive(profile, as_of=as_of)
    failed: list[dict] = []
    unknown: list[str] = []
    skipped = 0
    evaluated = 0

    for cond in conditions:
        if only_hard_verified and not (cond.get("hard") is True and cond.get("quote_verified") is True):
            continue
        key = cond.get("field")
        op = cond.get("op")
        if not isinstance(key, str) or key not in fields.FIELD_BY_KEY or op == "text":
            skipped += 1
            continue
        if op not in _VALUE_OPS and op not in _VALUE_FREE_OPS:
            skipped += 1
            continue
        wanted: Any = None
        if op in _VALUE_OPS:
            wanted = _parse_value(cond.get("value_json"))
            if wanted is _MISSING:
                skipped += 1
                continue
        actual = full.get(key)
        if actual is None:
            if key not in unknown:
                unknown.append(key)
            continue
        try:
            ok = _apply(op, actual, wanted)
        except _Mismatch:
            skipped += 1
            continue
        evaluated += 1
        if not ok:
            failed.append(cond)

    if failed:
        result: Literal["pass", "fail", "unknown"] = "fail"
    elif evaluated > 0 and not unknown and skipped == 0:
        result = "pass"
    else:
        result = "unknown"
    return EvalResult(result=result, failed=failed, unknown_fields=unknown, skipped=skipped)


def snapshot_deps(keys: Iterable[str], profile: dict[str, Any], *, as_of: date) -> dict[str, Any]:
    """Record the (derived) profile values a verdict rested on; unknown values are None."""
    full = fields.derive(profile, as_of=as_of)
    return {k: full.get(k) for k in keys if k in fields.FIELD_BY_KEY}


def deps_unchanged(deps: dict[str, Any], profile: dict[str, Any], *, as_of: date) -> bool:
    full = fields.derive(profile, as_of=as_of)
    return all(full.get(k) == v for k, v in deps.items())
