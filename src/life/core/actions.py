"""Actions: what can be done in life, each written once and called from both a screen and the chat.

A domain writes the thing as a function of (ctx, **args) in its actions.py and registers it:

    @action("app.purge", label="앱 완전히 지우기", confirm="type_name",
            params={"app_id": Param("int", "지울 앱")}, describe=_describe_purge, confirm_name=_app_name)
    def purge_app(ctx, app_id: int) -> dict:
        ...                                    # checks who may (raise ActionError(403, ...)), does it, returns a dict

- The screen's API route calls it:        actions.run(ctx, "app.purge", {...}, typed=name)
- The chat offers it to the model (catalog), shows a card for the one the model picked (describe) and
  runs it when the member presses 적용:      actions.run(ctx, key, args, typed=...)

So a button and a sentence do the same thing, with the same checks. Rules (docs/impl/00-ground-rules.md):
- An action function never trusts its caller: it checks ownership and state itself.
- Expected refusals are ActionError(status, message) with a message the member can read.
- confirm: what the screen asks before it runs: "none" (nothing), "card" (a yes), "type_name" (the
  member types confirm_name(ctx, args), e.g. the app's name, to go on). In the chat nothing runs
  before the member presses 적용 on its card, whatever this says; a type_name card also asks for the name.
- secret=True: passwords and account values. Never run from the chat, never put in a prompt; the chat
  gives the link from `where` instead.
- chat=False: needs the device in the member's hand (its push subscription): not offered
  to the chat.
- A secret or chat=False action is a link to its screen in the chat. Of its arguments only those
  declared Param(where=True) are read there (which app's screen); the rest never come through the chat.
- outcome(ctx, args, result): what the chat says once the thing is done, when "했어요" is not all of
  it: a line, a page to open, or words that exist only in this answer (outcome() below).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from life.core import events

log = logging.getLogger("life.actions")

CONFIRM = ("none", "card", "type_name")
ADMIN_ONLY = "관리자만 할 수 있어요."
TYPES = ("int", "str", "bool", "date", "number", "list", "object")


class ActionError(Exception):
    """A refusal the member can read. status follows HTTP (400 wrong input, 403 not allowed, 404 not
    found, 409 not in a state for it)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Param:
    type: str                      # one of TYPES
    description: str = ""          # for the chat's model: what to put here
    required: bool = True
    choices: tuple = ()            # the only values allowed, when given
    where: bool = False            # of a screen-only action: it says which screen, so the chat may give it


@dataclass
class Action:
    key: str                                              # "<domain>.<verb>", e.g. "app.purge"
    label: str                                            # what the member sees on the card
    fn: Callable[..., Any]
    params: dict[str, Param] = field(default_factory=dict)
    confirm: str = "card"
    admin_only: bool = False
    secret: bool = False
    chat: bool = True
    describe: Callable[[Any, dict], str] | None = None    # (ctx, args) -> one line for the card
    confirm_name: Callable[[Any, dict], str] | None = None  # (ctx, args) -> what must be typed
    where: Callable[[Any, dict], str] | str | None = None   # the screen that does the same (a link)
    help: str = ""                                        # for the chat's model: when to pick it
    outcome: Callable[[Any, dict, Any], dict | None] | None = None  # (ctx, args, result) -> said after


_actions: dict[str, Action] = {}


def action(key: str, *, label: str, params: dict[str, Param] | None = None, confirm: str = "card",
           admin_only: bool = False, secret: bool = False, chat: bool = True,
           describe: Callable[[Any, dict], str] | None = None,
           confirm_name: Callable[[Any, dict], str] | None = None,
           where: Callable[[Any, dict], str] | str | None = None, help: str = "",
           outcome: Callable[[Any, dict, Any], dict | None] | None = None):
    """Register the decorated function as an action. The function stays callable as it is."""
    if confirm not in CONFIRM:
        raise ValueError(f"confirm must be one of {CONFIRM}: {confirm!r}")
    if confirm == "type_name" and confirm_name is None:
        raise ValueError(f"{key}: confirm='type_name' needs confirm_name")
    for name, param in (params or {}).items():
        if param.type not in TYPES:
            raise ValueError(f"{key}.{name}: unknown type {param.type!r}")

    def register(fn):
        _actions[key] = Action(key=key, label=label, fn=fn, params=dict(params or {}), confirm=confirm,
                               admin_only=admin_only, secret=secret, chat=chat and not secret, describe=describe,
                               confirm_name=confirm_name, where=where, help=help, outcome=outcome)
        return fn

    return register


def get(key: str) -> Action | None:
    return _actions.get(key)


def all_actions() -> list[Action]:
    return sorted(_actions.values(), key=lambda a: a.key)


# --- arguments ---------------------------------------------------------------------------------------


def _clean_value(name: str, param: Param, value: Any) -> Any:
    kind = param.type
    ok = True
    if kind == "int":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif kind == "number":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif kind == "bool":
        ok = isinstance(value, bool)
    elif kind == "str":
        ok = isinstance(value, str)
        value = value.strip() if ok else value
    elif kind == "date":
        ok = isinstance(value, str)
        if ok:
            try:
                date.fromisoformat(value)
            except ValueError:
                ok = False
    elif kind == "list":
        ok = isinstance(value, list)
    elif kind == "object":
        ok = isinstance(value, dict)
    if not ok or (param.choices and value not in param.choices):
        raise ActionError(400, "요청 내용을 확인해 주세요.")
    return value


def clean_args(act: Action, args: dict | None) -> dict:
    """The arguments the action declared, checked by type. Unknown names are an error (a typo in a
    route, or the model making one up)."""
    args = args or {}
    if not isinstance(args, dict) or any(name not in act.params for name in args):
        raise ActionError(400, "요청 내용을 확인해 주세요.")
    out = {}
    for name, param in act.params.items():
        if args.get(name) is None:
            if param.required:
                raise ActionError(400, "요청 내용을 확인해 주세요.")
            continue
        out[name] = _clean_value(name, param, args[name])
    return out


def _where_args(act: Action, args: Any) -> dict:
    """Of what was given for a screen-only action, the arguments that say which screen (Param.where),
    checked by type. Everything else is dropped unread: a password or an account's values may be in
    there, and they go nowhere."""
    given = args if isinstance(args, dict) else {}
    out = {}
    for name, param in act.params.items():
        if not param.where:
            continue
        if given.get(name) is None:
            if param.required:
                raise ActionError(400, "요청 내용을 확인해 주세요.")
            continue
        out[name] = _clean_value(name, param, given[name])
    return out


# --- running -----------------------------------------------------------------------------------------


def run(ctx, key: str, args: dict | None = None, *, typed: str | None = None, source: str = "screen") -> Any:
    """Do it for ctx's member. `typed` is what the member typed for a type_name action. `source` is
    "screen" or "chat" (a secret action refuses the chat). Raises ActionError for a refusal."""
    act = _actions.get(key)
    if act is None:
        raise ActionError(404, "그런 기능은 없어요.")
    if source == "chat" and not act.chat:
        raise ActionError(403, "이 일은 화면에서 직접 해 주세요.")
    if act.admin_only and not ctx.is_admin:
        raise ActionError(403, ADMIN_ONLY)
    clean = clean_args(act, args)
    if act.confirm == "type_name":
        expected = act.confirm_name(ctx, clean)
        if not isinstance(typed, str) or typed.strip() != expected:
            raise ActionError(400, "이름을 그대로 적어 주세요.")
    result = act.fn(ctx, **clean)
    events.publish("action", member_id=ctx.member_id, key=key)
    return result


def describe(ctx, key: str, args: dict | None = None) -> dict:
    """What the chat's card shows for a picked action, before anything is done: its label, one line on
    what will happen, how it is confirmed (and what to type). For an action the chat cannot run
    (secret, device-bound) it is the screen to go to: only the arguments that say which screen are
    read and given back (_where_args), and `describe` and `where` are called with those alone.
    Raises ActionError when the arguments are wrong or the thing is not there."""
    act = _actions.get(key)
    if act is None:
        raise ActionError(404, "그런 기능은 없어요.")
    if act.admin_only and not ctx.is_admin:
        raise ActionError(403, ADMIN_ONLY)
    clean = clean_args(act, args) if act.chat else _where_args(act, args)
    out = {"key": key, "label": act.label, "args": clean, "confirm": act.confirm,
           "text": act.describe(ctx, clean) if act.describe else act.label}
    if act.confirm == "type_name" and act.chat:
        out["type"] = act.confirm_name(ctx, clean)
    if act.where is not None:
        out["url"] = act.where(ctx, clean) if callable(act.where) else act.where
    if not act.chat:
        out["screen_only"] = True
    return out


def catalog(ctx=None) -> list[dict]:
    """The actions as the chat's model reads them: key, label, when to pick it, the arguments. The ones
    the chat cannot run (secret, device-bound) are listed with screen_only so it can point to the screen."""
    out = []
    for act in all_actions():
        if act.admin_only and ctx is not None and not ctx.is_admin:
            continue
        row = {"key": act.key, "label": act.label, "confirm": act.confirm,
               "params": {name: {"type": p.type, "description": p.description, "required": p.required,
                                 **({"choices": list(p.choices)} if p.choices else {})}
                          for name, p in act.params.items()}}
        if act.help:
            row["help"] = act.help
        if not act.chat:
            row["screen_only"] = True
            row["params"] = {name: spec for name, spec in row["params"].items() if act.params[name].where}
        out.append(row)
    return out


def outcome(ctx, key: str, args: dict | None, result: Any) -> dict:
    """What the chat tells the member once an action is done, when "했어요" is not all of it (a screen
    shows its own). Any of:
      text  one line in place of "했어요" (it did not start: one is already going)
      url   the page of life where the result is (a path)
      once  words that exist only in this answer, like an invitation link: shown this one time,
            never kept and never put in a prompt. A path of life is shown as a whole address.
    {} for an action that says nothing, which is most. What the action's `outcome` gives beyond
    these is dropped; if it fails, the thing is done all the same and nothing more is said."""
    act = _actions.get(key)
    if act is None or act.outcome is None:
        return {}
    try:
        told = act.outcome(ctx, dict(args or {}), result) or {}
    except Exception:  # noqa: BLE001
        log.exception("action %s: its outcome failed", key)
        return {}
    out = {name: told[name].strip() for name in ("text", "url", "once")
           if isinstance(told.get(name), str) and told[name].strip()}
    if "url" in out and (not out["url"].startswith("/") or out["url"].startswith("//")):
        del out["url"]
    return out
