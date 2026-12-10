"""What a member sets on the home and the briefing, each written once for the screen and the chat
(life.core.actions): which of the two / opens, hiding a row of 다가오는 일, the order of the app icons.

docs/impl/40-assistant-briefing.md"""

from __future__ import annotations

import json
import re

from life.assistant.briefing import hub
from life.core import registry
from life.core.actions import ActionError, Param, action
from life.core.db import kv
from life.tools.appkit import repo as app_repo

HOME_LABELS = {"apps": "홈", "briefing": "브리핑"}
APP_KEY = re.compile(r"[a-z]+\d*")  # a built-in app's key (benefits) or app<id> for one a member made
ORDER_MAX = 200


@action("prefs.home", label="첫 화면 바꾸기",
        params={"value": Param("str", "apps = 홈 (위젯과 앱들), briefing = 브리핑", choices=hub.HOME_CHOICES)},
        describe=lambda ctx, args: f"life를 열면 {HOME_LABELS[args['value']]}부터 보이게 해요.",
        where="/settings#home", help="life를 열 때 처음 보이는 화면을 홈이나 브리핑으로 바꿀 때.")
def set_home(ctx, value: str) -> dict:
    """What / opens: the home (apps) or the briefing."""
    kv.set(ctx.me, hub.KV_HOME, value)
    return {"ok": True, "value": value}


def _describe_seen(ctx, args: dict) -> str:
    row = next((r for r in hub.coming_rows(ctx.me, registry.reports(ctx), ctx.today, hidden=False)
                if r["key"] == args["key"]), None)
    what = f"'{row['title']}'" if row else "그 일"
    return f"{what}을(를) 다가오는 일에 다시 보여요." if args.get("undo") else f"{what}을(를) 다가오는 일에서 숨겨요."


@action("coming.seen", label="다가오는 일에서 숨기기",
        params={"key": Param("str", "the row's key, as 다가오는 일 lists it"),
                "date": Param("date", "the row's date (YYYY-MM-DD), as 다가오는 일 lists it"),
                "undo": Param("bool", "true shows a hidden row again", required=False)},
        describe=_describe_seen, where="/briefing#today",
        help="다가오는 일의 한 줄을 확인했다고 숨길 때 (날짜가 바뀌면 다시 보여요). undo로 되돌려요.")
def hide_coming(ctx, key: str, date: str, undo: bool = False) -> dict:
    """다가오는 일 → 확인: hide that row until its date changes."""
    if not key or len(key) > 80:
        raise ActionError(400, "어떤 일인지 알 수 없어요.")
    seen = hub.seen_rows(ctx.me, ctx.today)
    if undo:
        seen.pop(key, None)
    else:
        seen[key] = date
    kv.set(ctx.me, hub.KV_COMING_SEEN, json.dumps(seen, ensure_ascii=False))
    return {"ok": True}


def _app_name(ctx, key: str) -> str:
    builtin = registry.get(key)
    if builtin is not None:
        return builtin.name
    made = app_repo.get_app(ctx.me, int(key[3:])) if key.startswith("app") and key[3:].isdigit() else None
    return made["name"] if made else key


def _describe_order(ctx, args: dict) -> str:
    names = [_app_name(ctx, k) for k in args["order"] if isinstance(k, str) and APP_KEY.fullmatch(k)]
    return "홈의 앱을 이 순서로 놓아요: " + ", ".join(names[:8]) + (" …" if len(names) > 8 else "")


@action("prefs.app_order", label="홈의 앱 순서 바꾸기",
        params={"order": Param("list", "app keys in the new order, first to last: a built-in app's key "
                                       "(benefits, stocks) or app<id> for an app the member made. "
                                       "Apps left out keep their order after these.")},
        describe=_describe_order, where="/apps",
        help="홈 화면의 앱 아이콘 순서를 바꿀 때 (화면에서는 길게 눌러 끌어요).")
def set_app_order(ctx, order: list) -> dict:
    """The home's app icons in the order given; the ones not named keep the order they had, after
    these (the screen always names them all)."""
    if len(order) > ORDER_MAX or not all(isinstance(k, str) and APP_KEY.fullmatch(k) for k in order):
        raise ActionError(400, "앱 순서를 알 수 없어요.")
    rest = [k for k in hub.app_order(ctx.me) if k not in order]
    kv.set(ctx.me, hub.KV_APP_ORDER, json.dumps(list(dict.fromkeys(order + rest))[:ORDER_MAX]))
    return {"ok": True}
