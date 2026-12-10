"""먼저 말 거는 비서: what a member can do about it, written once for the screen and the chat.

    prefs.nudge   how often it comes and what it brings (설정 > 비서, the intro's three buttons)
    nudge.react   해 줘 / 좋아요 / 관심 없어요 on one item it brought (the chat bubble's buttons)
    nudge.less    덜 자주 (under the bubble)

The chat's model reads the numbers of a message and its items in repo.history_text ("메시지 N",
"항목 N"), which the chat puts into its prompt.

docs/impl/43-assistant-suggest.md
"""

from __future__ import annotations

from life.assistant.suggest import prefs, repo
from life.core.actions import ActionError, Param, action

NOT_FOUND = "찾지 못했어요."
NOTHING_TO_CHANGE = "바꿀 것이 없어요."
UNKNOWN_PREFS = "비서 설정을 알 수 없어요."
UNKNOWN_REACTION = "반응을 알 수 없어요."

KIND_NAMES = ", ".join(f"{key}({label})" for key, label in prefs.KIND_LABELS.items())
REACTION_LINES = {"acted": "비서가 가져온 '{title}'을(를) 하기로 한 것으로 적어 둬요.",
                  "liked": "비서가 가져온 '{title}'에 '좋아요'라고 답해요. 이런 걸 더 가져와요.",
                  "dismissed": "비서가 가져온 '{title}'에 '관심 없어요'라고 답해요. 한 달 동안 이 주제는 가져오지 않아요."}


# --- prefs.nudge -----------------------------------------------------------------------------------


def _kinds_after(ctx, kinds, add, remove) -> list[str] | None:
    """The kinds the member takes after this: the whole list as given (the boxes of 설정), or the
    present one with some turned on and off (a sentence in the chat). None: the kinds stay.
    A kind that was taken out (prefs.REMOVED_KINDS) is dropped; any other unknown name is refused."""
    if kinds is None and add is None and remove is None:
        return None
    for names in (kinds, add, remove):
        if names is not None and any(k not in prefs.KINDS and k not in prefs.REMOVED_KINDS for k in names):
            raise ActionError(400, UNKNOWN_PREFS)
    chosen = set(prefs.kinds_of(ctx.me) if kinds is None else kinds)
    chosen = (chosen | set(add or ())) - set(remove or ())
    return [k for k in prefs.KINDS if k in chosen]


def _level_line(level: str) -> str:
    if level == "off":
        return "비서가 먼저 말을 걸지 않게 꺼요."
    return (f"비서가 먼저 찾아오는 횟수를 '{prefs.LEVEL_LABELS[level]}'(일주일에 {prefs.LEVELS[level]}번까지)"
            "(으)로 바꿔요.")


def _describe_prefs(ctx, args: dict) -> str:
    lines = []
    if args.get("level") is not None:
        lines.append(_level_line(args["level"]))
    kinds = _kinds_after(ctx, args.get("kinds"), args.get("add"), args.get("remove"))
    if kinds is not None:
        names = ", ".join(prefs.KIND_LABELS[k] for k in kinds)
        lines.append(f"비서가 가져올 것을 '{names}'(으)로 정해요." if kinds
                     else "비서가 가져올 것을 모두 꺼요. 가져올 것이 없으면 찾아오지 않아요.")
    if not lines:
        raise ActionError(400, NOTHING_TO_CHANGE)
    return " ".join(lines)


@action("prefs.nudge", label="비서 설정 바꾸기", describe=_describe_prefs,
        help="비서가 먼저 말을 거는 횟수를 정하거나 끄고 싶다고 할 때, 비서가 가져오는 것의 종류를 켜고 끌 때. "
             "'조금만 덜 자주'는 nudge.less를 쓴다.",
        params={
            "level": Param("str", "얼마나 자주 먼저 말을 걸지: off(끄기), sometimes(가끔: 일주일에 2번까지), "
                                  "normal(보통: 4번까지), often(자주: 매일까지)", required=False,
                           choices=tuple(prefs.LEVELS)),
            "kinds": Param("list", f"가져올 것 전체를 한 번에 정할 때만: {KIND_NAMES} 중 받을 것을 모두 적는다. "
                                   "적지 않은 것은 꺼진다", required=False),
            "add": Param("list", "지금 받는 것에 더 켤 종류 (위 이름으로)", required=False),
            "remove": Param("list", "지금 받는 것에서 끌 종류 (위 이름으로). 한두 가지만 바꿀 때는 kinds 말고 "
                                    "add와 remove를 쓴다", required=False),
            "nudge_id": Param("int", "비서의 첫 인사(먼저 찾아와도 되는지 묻는 글)에 답하는 것이면 그 글의 메시지 번호",
                              required=False),
        })
def set_nudge_prefs(ctx, level: str | None = None, kinds: list | None = None, add: list | None = None,
                    remove: list | None = None, nudge_id: int | None = None) -> dict:
    """How often and what. Everything is checked before anything is saved. With nudge_id and a
    level it is the answer to that intro."""
    if level is None and kinds is None and add is None and remove is None:
        raise ActionError(400, NOTHING_TO_CHANGE)
    if level is not None and level not in prefs.LEVELS:
        raise ActionError(400, UNKNOWN_PREFS)
    chosen = _kinds_after(ctx, kinds, add, remove)
    if nudge_id is not None and level is not None:
        repo.answer_intro(ctx.me, nudge_id, level)
        level = None
    prefs.set_prefs(ctx.me, level=level, kinds=chosen)
    return {"ok": True, "level": prefs.level_of(ctx.me), "kinds": prefs.kinds_of(ctx.me)}


# --- nudge.react -----------------------------------------------------------------------------------


def _describe_react(ctx, args: dict) -> str:
    item = repo.get_item(ctx.me, args["item_id"])
    if item is None:
        raise ActionError(404, NOT_FOUND)
    return REACTION_LINES[args["reaction"]].format(title=item["title"])


@action("nudge.react", label="비서가 가져온 것에 답하기", describe=_describe_react,
        help="비서가 먼저 가져온 항목 하나를 두고 좋다, 관심 없다, 하겠다고 할 때. 그 항목이 말하는 일 자체"
             "(앱 만들기 등)는 따로 한다. '[이미 답함: …]'이 붙은 항목에 같은 답을 다시 하지 않는다.",
        params={
            "item_id": Param("int", "답할 항목의 번호: 대화 기록에서 비서가 먼저 보낸 글의 '항목 N'"),
            "reaction": Param("str", "acted(해 줘, 열기: 하기로 함), liked(좋아요: 이런 걸 더 가져옴), "
                                     "dismissed(관심 없어요: 이 주제는 한 달 쉼)", choices=repo.REACTIONS),
        })
def react(ctx, item_id: int, reaction: str) -> dict:
    """The member's answer to one item of theirs."""
    try:
        done = repo.react(ctx.me, item_id, reaction)
    except ValueError:
        raise ActionError(400, UNKNOWN_REACTION) from None
    if done is None:
        raise ActionError(404, NOT_FOUND)
    return {"ok": True, "reaction": reaction}


# --- nudge.less ------------------------------------------------------------------------------------


def _describe_less(ctx, args: dict) -> str:
    if args.get("nudge_id") is not None and repo.get_nudge(ctx.me, args["nudge_id"]) is None:
        raise ActionError(404, NOT_FOUND)
    return f"비서가 한 단계 덜 자주 찾아오게 해요. 지금은 일주일에 {prefs.weekly_cap(ctx.me, ctx.today)}번까지예요."


@action("nudge.less", label="비서가 덜 자주 오게 하기", describe=_describe_less,
        help="비서가 너무 자주 온다고 할 때 한 단계 줄인다(두 단계까지). 아예 끄려면 prefs.nudge의 level=off.",
        params={"nudge_id": Param("int", "어느 글에 답하는 것인지: 대화 기록의 '메시지 N'. 모르면 비워 둔다",
                                  required=False)})
def less(ctx, nudge_id: int | None = None) -> dict:
    """덜 자주. With nudge_id that message counts as answered (not as left alone)."""
    if nudge_id is not None and repo.get_nudge(ctx.me, nudge_id) is None:
        raise ActionError(404, NOT_FOUND)
    return {"ok": True, **repo.less_often(ctx.me, nudge_id)}
