"""설정: what a member changes in the sections this domain owns, written once for the screen and the chat.

    prefs.theme   화면 테마: follow the phone, light or dark
    models.set    AI 모델 (the admin): one provider on or off, its share of calls, its two grades' models
    models.even   AI 모델 (the admin): the providers that are on take equal turns

Every other section's actions come with the domain that brings the section.

docs/impl/46-assistant-settings.md
"""

from __future__ import annotations

from life.core.actions import ActionError, Param, action
from life.core.db import kv
from life.core.llm import models
from life.core.web.server import KV_THEME, THEME_CHOICES

CHOOSE_THEME = "화면 테마는 시스템, 밝게, 어둡게 중에서 골라 주세요."
THEME_LINES = {"system": "화면 테마를 '시스템'으로 바꿔요. 휴대폰 설정을 따라가요.",
               "light": "화면 테마를 '밝게'로 바꿔요.",
               "dark": "화면 테마를 '어둡게'로 바꿔요."}


def _describe_theme(ctx, args: dict) -> str:
    return THEME_LINES[args["value"]]


@action("prefs.theme", label="화면 테마 바꾸기", describe=_describe_theme,
        help="화면을 밝게, 어둡게, 또는 휴대폰 설정을 따르게 해 달라고 할 때. 내가 만든 앱 화면도 같이 바뀐다.",
        params={"value": Param("str", "system(시스템: 휴대폰 설정을 따름), light(밝게), dark(어둡게)",
                               choices=THEME_CHOICES)})
def set_theme(ctx, value: str) -> dict:
    """One choice for every device of the member; the app screens follow it too."""
    if value not in THEME_CHOICES:
        raise ActionError(400, CHOOSE_THEME)
    kv.set(ctx.me, KV_THEME, value)
    return {"ok": True, "value": value}


# ---- AI 모델 (the admin) ----

NO_MODEL = "모델 이름이 올바르지 않아요."
NO_EFFORT = "생각 깊이는 {choices} 중에서 골라 주세요."
LAST_ONE = "적어도 하나는 켜 둬야 해요."


def _describe_models(ctx, args: dict) -> str:
    label = models.LABELS[args["provider"]]
    parts = []
    if "on" in args:
        parts.append("켜요" if args["on"] else "꺼요")
    if "weight" in args:
        parts.append(f"비율 {args['weight']}" + (" (다른 곳이 실패할 때만)" if args["weight"] == 0 else ""))
    for tier in models.TIERS:
        if args.get(f"{tier}_model"):
            parts.append(f"{models.TIER_LABELS[tier]} {args[f'{tier}_model']}")
    return f"AI 모델 {label}: " + (", ".join(parts) or "그대로")


@action("models.set", label="AI 모델 바꾸기", admin_only=True, describe=_describe_models,
        help="GPT·Claude·Gemini 중 하나를 켜거나 끄거나, 부르는 비율(예: GPT 50 Claude 20 Gemini 30)이나 "
             "고성능·일반 모델을 바꿔 달라고 할 때. 공급자마다 한 번씩 부른다. 비율 0은 다른 곳이 실패할 때만 쓴다.",
        params={"provider": Param("str", "codex(GPT), claude(Claude), gemini(Gemini)", choices=models.PROVIDERS),
                "on": Param("bool", "켜기(true)/끄기(false)", required=False),
                "weight": Param("int", "부르는 비율 0~100", required=False),
                "high_model": Param("str", "고성능 모델 이름", required=False),
                "high_effort": Param("str", "고성능 생각 깊이(GPT·Claude만: low, medium, high, xhigh)", required=False),
                "normal_model": Param("str", "일반 모델 이름", required=False),
                "normal_effort": Param("str", "일반 생각 깊이(GPT·Claude만)", required=False)})
def set_models(ctx, provider: str, on: bool | None = None, weight: int | None = None,
               high_model: str | None = None, high_effort: str | None = None,
               normal_model: str | None = None, normal_effort: str | None = None) -> dict:
    if provider not in models.PROVIDERS:
        raise ActionError(400, "GPT, Claude, Gemini 중에서 골라 주세요.")
    setups = models.load()
    setup = setups[provider]
    if on is not None:
        if not on and not any(s.on for k, s in setups.items() if k != provider):
            raise ActionError(400, LAST_ONE)
        setup.on = on
    if weight is not None:
        if not 0 <= weight <= 100:
            raise ActionError(400, "비율은 0부터 100까지예요.")
        setup.weight = weight
    for tier, model, effort in (("high", high_model, high_effort), ("normal", normal_model, normal_effort)):
        current_model, current_effort = setup.model(tier)
        if model:
            if not models.valid_model(model):
                raise ActionError(400, NO_MODEL)
            current_model = model
        if effort:
            if effort not in models.EFFORTS[provider]:
                raise ActionError(400, NO_EFFORT.format(choices=", ".join(models.EFFORTS[provider]) or "없음"))
            current_effort = effort
        setup.models[tier] = (current_model, current_effort)
    models.save(setups)
    return {"ok": True, "provider": provider, "on": setup.on, "weight": setup.weight,
            "models": {t: list(setup.model(t)) for t in models.TIERS}}


@action("models.even", label="AI 모델 고르게 돌려 쓰기", admin_only=True,
        describe=lambda ctx, args: "켜 둔 AI 모델을 같은 비율로 번갈아 써요.",
        help="켜 둔 GPT·Claude·Gemini를 번갈아(같은 비율로) 써 달라고 할 때.")
def even_models(ctx) -> dict:
    setups = models.load()
    on = [k for k, s in setups.items() if s.on]
    if not on:
        raise ActionError(400, LAST_ONE)
    for key in on:
        setups[key].weight = 100 // len(on)
    models.save(setups)
    return {"ok": True, "weights": {k: setups[k].weight for k in on}}
