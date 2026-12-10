"""설정: what the sections this domain owns show. No HTTP here.

docs/impl/46-assistant-settings.md
"""

from __future__ import annotations

from datetime import datetime

from life.core.llm import models, usage

PAID_BY = {"codex": "ChatGPT 구독 한도", "claude": "Claude API 크레딧", "gemini": "Antigravity(구글) 요금제 한도"}
HOW_TO = {
    "codex": "서버 PC에 Codex 앱이나 CLI를 설치하고 ChatGPT 계정으로 로그인해 두면 돼요.",
    "claude": "Claude Console에서 워크스페이스에 묶인 API 키를 만들어 life 폴더의 secrets\\anthropic.key 파일에 넣어 주세요.",
    "gemini": ("서버 PC의 PowerShell에서 irm https://antigravity.google/cli/install.ps1 | iex 로 설치하고, "
               "agy를 한 번 실행해 구글 계정으로 로그인해 주세요. 구글 약관상 다른 앱이 이 로그인을 쓰면 계정이 "
               "정지될 수 있어요."),
}


def _ready(key: str) -> bool:
    """Whether the provider can be called at all on this PC (installed, or a key in place)."""
    try:
        if key == "codex":
            from life.core.llm.codex_cli import find_codex_exe

            find_codex_exe()
            return True
        if key == "claude":
            return models._claude_key_present()
        if key == "gemini":
            from life.core.llm.agy_cli import installed

            return installed()
    except Exception:  # noqa: BLE001 - a lookup that fails means "not ready"
        return False
    return False


def _when(stamp: str | None) -> str:
    try:
        return datetime.fromisoformat(stamp).strftime("%m-%d %H:%M") if stamp else ""
    except ValueError:
        return ""


def roles(setups: dict[str, models.Setup]) -> dict[str, str]:
    """What each provider does now: its share of first picks, or only helping, or nothing."""
    total = sum(s.weight for s in setups.values() if s.on)
    first = " · 앱 만들기 먼저" if models.claude_tasks() else ""
    out = {}
    for key, setup in setups.items():
        if not setup.on:
            out[key] = "쓰지 않음"
            continue
        part = "다른 곳이 실패할 때만" if setup.weight == 0 else f"호출의 {round(100 * setup.weight / total)}%"
        if total == 0:
            part = "번갈아"
        out[key] = part + (first if key == "claude" else "")
    return out


def model_setup_view() -> list[dict]:
    """설정 > AI 모델 (the admin): each provider, whether it is on, its share and its two grades."""
    setups = models.load()
    state = models.read_state()
    said = roles(setups)
    rows = []
    for key, setup in setups.items():
        entry = (state.get("providers") or {}).get(key) or {}
        role = said[key]
        ready = _ready(key)
        last = []
        if entry.get("last_ok"):
            last.append(f"마지막 성공 {_when(entry['last_ok'])}")
        if entry.get("last_error_at") and entry.get("last_error_at", "") > entry.get("last_ok", ""):
            last.append(f"마지막 실패 {_when(entry['last_error_at'])}: {entry.get('last_error', '')}")
        if models.resting(key, state):
            last.append(f"{_when(entry.get('rest_until'))}까지 쉬는 중(실패해서 건너뛰어요)")
        tiers = []
        for tier in models.TIERS:
            model, effort = setup.model(tier)
            options = list(dict.fromkeys([model, *models.KNOWN_MODELS[key]]))
            tiers.append({"key": tier, "label": models.TIER_LABELS[tier], "model": model, "effort": effort,
                          "options": options, "efforts": list(models.EFFORTS[key])})
        rows.append({"key": key, "label": models.LABELS[key], "via": models.VIA[key], "on": setup.on,
                     "weight": setup.weight, "role": role, "ready": ready, "how_to": HOW_TO[key],
                     "last": last, "tiers": tiers})
    return rows


def model_usage_view() -> list[dict]:
    """설정 > 모델 사용량 (the admin): each provider, its part now and how much it used."""
    said = roles(models.load())
    return [{**row, "label": models.LABELS.get(row["key"], row["key"]), "role": said.get(row["key"], ""),
             "paid_by": PAID_BY.get(row["key"], "")}
            for row in usage.summary()]
