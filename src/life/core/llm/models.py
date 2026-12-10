"""Which models answer: the three providers, the two grades of each, the share of calls each one
gets, and what happened to each lately. See docs/impl/11-core-llm.md section 7.

    models.json      what the admin chose (설정 > AI 모델, or the chat); defaults from life.toml when absent
    llm-state.json   the turns of the rotation and each provider's last success, failure and rest

Both live in the life home and are re-read on every call, so a change applies to the next call.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from life.core.config import home, settings

log = logging.getLogger("life.llm.models")

PROVIDERS = ("codex", "claude", "gemini")
LABELS = {"codex": "GPT", "claude": "Claude", "gemini": "Gemini"}
VIA = {"codex": "ChatGPT 로그인(Codex)", "claude": "Claude API 키", "gemini": "구글 로그인(Antigravity CLI)"}
TIERS = ("high", "normal")
TIER_LABELS = {"high": "고성능", "normal": "일반"}
OLD_TIERS = {"smart": "high", "mid": "normal", "fast": "normal"}  # the three grades before 2026-12-10

# (model, effort) by provider and grade. Gemini's effort is part of its model name (agy's slugs).
DEFAULT_MODELS: dict[str, dict[str, tuple[str, str]]] = {
    "codex": {"high": ("gpt-6.2-astra", "medium"), "normal": ("gpt-6.2-sol", "medium")},
    "claude": {"high": ("claude-opus-5-5", "high"), "normal": ("claude-sonnet-5-5", "high")},
    "gemini": {"high": ("gemini-4-neon-high", ""), "normal": ("gemini-4-hydrogen-medium", "")},
}
# What the settings card offers besides the model in use (a model list a provider reports comes first).
KNOWN_MODELS: dict[str, tuple[str, ...]] = {
    "codex": ("gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"),
    "claude": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"),
    "gemini": ("gemini-4-neon-high", "gemini-4-neon-medium", "gemini-4-carbon-high", "gemini-4-hydrogen-high",
               "gemini-4-hydrogen-medium", "gemini-4-argon-high"),
}
EFFORTS: dict[str, tuple[str, ...]] = {
    "codex": ("low", "medium", "high", "xhigh"),
    "claude": ("low", "medium", "high", "xhigh", "max"),
    "gemini": (),
}
CONFIG_FILE = "models.json"
STATE_FILE = "llm-state.json"
REST_QUOTA = timedelta(minutes=60)  # a provider whose limit is reached is skipped this long
REST_ERROR = timedelta(minutes=10)  # one that failed otherwise (login, network, timeout)
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,80}$")


def normalize_tier(tier: str) -> str:
    tier = OLD_TIERS.get(tier, tier)
    if tier not in TIERS:
        raise ValueError(f"unknown tier {tier!r}")
    return tier


@dataclass
class Setup:
    """One provider as the admin set it up."""

    key: str
    on: bool
    weight: int  # its share of first picks, 0..100; 0 = only when another one fails
    models: dict[str, tuple[str, str]] = field(default_factory=dict)  # grade -> (model, effort)

    def model(self, tier: str) -> tuple[str, str]:
        return self.models.get(normalize_tier(tier)) or DEFAULT_MODELS[self.key][normalize_tier(tier)]

    def as_json(self) -> dict:
        return {"on": self.on, "weight": self.weight,
                **{t: {"model": m, "effort": e} for t, (m, e) in self.models.items()}}


def valid_model(name: object) -> bool:
    return isinstance(name, str) and bool(_MODEL_RE.match(name))


def _legacy_defaults() -> dict[str, Setup]:
    """No models.json yet: what life.toml said before (2026-12-10). The main provider takes every
    call, Claude helps (first for claude_tasks, else when the main one fails) when it has a key."""
    cfg = settings()
    main = cfg.llm_provider if cfg.llm_provider in PROVIDERS else "codex"
    out = {k: Setup(k, on=k == main, weight=100 if k == main else 0, models=dict(DEFAULT_MODELS[k])) for k in PROVIDERS}
    if main != "claude" and (cfg.claude_tasks.strip() or _claude_key_present()):
        out["claude"].on = True
    return out


def _claude_key_present() -> bool:
    from life.core.config import secrets_dir

    return bool(settings().claude_api_key) or (secrets_dir() / "anthropic.key").is_file()


def config_path() -> Path:
    return home() / CONFIG_FILE


def load() -> dict[str, Setup]:
    """Every provider, in PROVIDERS order. A value that is missing or wrong in the file falls back."""
    path = config_path()
    if not path.is_file():
        return _legacy_defaults()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as exc:
        log.warning("models.json unreadable (%s); using the defaults", exc)
        return _legacy_defaults()
    providers = raw.get("providers") if isinstance(raw.get("providers"), dict) else {}
    out: dict[str, Setup] = {}
    for key in PROVIDERS:
        p = providers.get(key) if isinstance(providers.get(key), dict) else {}
        weight = p.get("weight")
        weight = int(weight) if isinstance(weight, (int, float)) and not isinstance(weight, bool) else 0
        chosen: dict[str, tuple[str, str]] = {}
        for tier in TIERS:
            m = p.get(tier) if isinstance(p.get(tier), dict) else {}
            model = m.get("model") if valid_model(m.get("model")) else DEFAULT_MODELS[key][tier][0]
            effort = m.get("effort") if m.get("effort") in EFFORTS[key] else DEFAULT_MODELS[key][tier][1]
            chosen[tier] = (model, effort)
        out[key] = Setup(key, on=bool(p.get("on")), weight=max(0, min(100, weight)), models=chosen)
    return out


def save(setups: dict[str, Setup]) -> None:
    data = {"providers": {k: setups[k].as_json() for k in PROVIDERS if k in setups}}
    _write_json(config_path(), data)


def model_for(key: str, tier: str) -> tuple[str, str]:
    """(model, effort) of a provider at a grade, as set up now."""
    return load()[key].model(tier)


def claude_tasks() -> frozenset[str]:
    """Tasks that start on Claude when it is on (life.toml claude_tasks, e.g. the app builder)."""
    return frozenset(t for t in re.split(r"[,\s]+", settings().claude_tasks) if t)


# --- state: the rotation's turns, rests and the last result of each provider ------------------


def state_path() -> Path:
    return home() / STATE_FILE


def read_state() -> dict:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def write_state(state: dict) -> None:
    try:
        _write_json(state_path(), state)
    except OSError as exc:  # several processes may write at once; losing one write is harmless
        log.warning("llm-state.json not written: %s", exc)


def _now() -> datetime:
    return datetime.now().astimezone()


def resting(key: str, state: dict | None = None, now: datetime | None = None) -> bool:
    entry = ((state if state is not None else read_state()).get("providers") or {}).get(key) or {}
    until = entry.get("rest_until")
    if not until:
        return False
    try:
        return datetime.fromisoformat(until) > (now or _now())
    except ValueError:
        return False


def note_result(key: str, *, ok: bool, error: str = "", rest: timedelta | None = None) -> None:
    """What a call to `key` came to: shown on the settings card, and a rest after a failure."""
    state = read_state()
    entry = state.setdefault("providers", {}).setdefault(key, {})
    now = _now()
    if ok:
        entry["last_ok"] = now.isoformat(timespec="seconds")
        entry.pop("rest_until", None)
    else:
        entry["last_error"] = error[:300]
        entry["last_error_at"] = now.isoformat(timespec="seconds")
        if rest:
            entry["rest_until"] = (now + rest).isoformat(timespec="seconds")
    write_state(state)


def next_turn(tier: str, weights: dict[str, int]) -> str:
    """Smooth weighted round robin over `weights` (all > 0): the provider whose turn it is. The
    counters are kept per grade in llm-state.json, so 50/20/30 holds across processes too."""
    state = read_state()
    turns = state.setdefault("turns", {}).setdefault(tier, {})
    total = sum(weights.values())
    for key, w in weights.items():
        turns[key] = float(turns.get(key, 0.0)) + w
    for key in list(turns):
        if key not in weights:
            del turns[key]
    pick = max(weights, key=lambda k: (turns[k], weights[k], -PROVIDERS.index(k)))
    turns[pick] -= total
    write_state(state)
    return pick
