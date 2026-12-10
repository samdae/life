"""설정: what a member changes in the sections this domain owns, written once for the screen and the chat.

    prefs.theme   화면 테마: follow the phone, light or dark

Every other section's actions come with the domain that brings the section.

docs/impl/46-assistant-settings.md
"""

from __future__ import annotations

from life.core.actions import ActionError, Param, action
from life.core.db import kv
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
