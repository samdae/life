"""Action cards: what life can do (life.core.actions), offered to the chat's model, shown to the
member as a card, and run when the turn is applied. docs/impl/41-assistant-chat.md

Whatever a button does, a sentence can do (docs/impl/00-ground-rules.md section 4). The prompt lists
the catalog; the model picks an action and its arguments; the turn keeps a card for each pick
(actions.describe); applying the turn runs the ticked ones (actions.run with source="chat"), through
the same checks the screen's button goes through.

- Nothing runs before the member applies it, whatever the action's `confirm` says.
- A pick is dropped when there is no such action, the member may not do it, or its arguments are
  refused. At most MAX_CARDS cards a turn.
- A secret or device-bound action (not `chat`) is only ever a link to its screen: of the model's
  arguments only those that say which screen are read (Param.where), and it is never run from here.
- What an action says once it is done (actions.outcome) is on its row: a line, a page to open, and
  words for this one time (`once`), which apply.py gives the page and does not keep.
"""

from __future__ import annotations

import logging
from typing import Any

from life.core import actions
from life.core import family as family_repo
from life.core.actions import ActionError
from life.core.context import Ctx
from life.core.db import conn as db_conn
from life.core.db import util as db_util
from life.core.profile.text import parse_json

log = logging.getLogger("life.pipeline")

MAX_CARDS = 3
TYPE_WORDS = {"int": "정수", "number": "숫자", "str": "글자", "bool": "true/false", "date": "YYYY-MM-DD",
              "list": "목록", "object": "객체"}
SCREEN_ONLY = "이 일은 화면에서 직접 해 주세요."
FAILED = "하지 못했어요. 잠시 뒤에 다시 해 주세요."


def ctx_of(me_conn, member_id: int | None = None) -> Ctx:
    """Who a turn acts for: the member of the connection, an admin or not by the family's list.
    Close it when done (its policy connection opens on first use); `me_conn` stays the caller's."""
    member_id = member_id or db_util.member_of(me_conn) or db_conn.OWNER_ID
    member = family_repo.get_member(me_conn, member_id)
    return Ctx(me=me_conn, member_id=member_id, is_admin=bool(member and member["is_admin"]))


# --- the prompt ----------------------------------------------------------------------------------------


def _param_text(name: str, param: dict) -> str:
    notes = [TYPE_WORDS.get(param["type"], param["type"])]
    if param.get("choices"):
        notes.append("다음 중 하나: " + " / ".join(str(c) for c in param["choices"]))
    if not param.get("required", True):
        notes.append("없어도 됨")
    text = f"{name} ({', '.join(notes)})"
    return f"{text}: {param['description']}" if param.get("description") else text


def catalog_text(ctx: Ctx) -> str:
    """What the member may ask for, one line an action, as the chat's prompt reads it."""
    lines = []
    for row in actions.catalog(ctx):
        line = f"- {row['key']}: {row['label']}"
        if row.get("screen_only"):
            line += " | 화면에서만"
            if row["params"]:
                line += " | 값: " + "; ".join(_param_text(name, p) for name, p in row["params"].items())
        elif row["params"]:
            line += " | 값: " + "; ".join(_param_text(name, p) for name, p in row["params"].items())
        else:
            line += " | 값 없음"
        if row.get("help"):
            line += f" | {row['help']}"
        lines.append(line)
    return "\n".join(lines) if lines else "없음"


# --- from the model's picks to cards -------------------------------------------------------------------


def _link_card(ctx: Ctx, act: actions.Action, args: Any) -> tuple[dict | None, str | None]:
    """(the card of an action the chat cannot run: where to do it, or None and why not). Of the
    model's arguments only those that say which screen are read (actions.describe drops the rest
    unread, so a secret one is never kept). SCREEN_ONLY when the action names no screen, or the
    model did not say which."""
    try:
        card = actions.describe(ctx, act.key, args)
    except ActionError as exc:
        return None, SCREEN_ONLY if exc.status == 400 else exc.message
    except Exception as exc:  # noqa: BLE001 - one card's fault; the rest of the turn still stands
        log.warning("chat: the link of %s failed: %s", act.key, exc)
        return None, SCREEN_ONLY
    url = card.get("url")
    if not isinstance(url, str) or not url.startswith("/"):
        return None, SCREEN_ONLY
    return {"key": act.key, "label": card["label"], "args": card["args"], "confirm": card["confirm"],
            "text": card["text"], "url": url, "screen_only": True}, None


def _card(ctx: Ctx, pick: Any) -> tuple[dict | None, str | None]:
    """(the card of one pick, or None and why the member cannot have it). A key that is no action at
    all is the model's own invention: left out without a word."""
    key = pick.get("key") if isinstance(pick, dict) else None
    act = actions.get(key) if isinstance(key, str) else None
    if act is None:
        return None, None
    if act.admin_only and not ctx.is_admin:
        return None, actions.ADMIN_ONLY
    if not act.chat:
        return _link_card(ctx, act, parse_json(pick.get("args_json")))
    try:
        return actions.describe(ctx, key, parse_json(pick.get("args_json"))), None
    except ActionError as exc:
        return None, exc.message
    except Exception as exc:  # noqa: BLE001 - one card's fault; the rest of the turn still stands
        log.warning("chat: the card of %s failed: %s", key, exc)
        return None, FAILED


def from_picks(ctx: Ctx, picks: Any) -> tuple[list[dict], list[str]]:
    """(cards, why the member cannot have some): a card for each action the model picked, the same
    one once, at most MAX_CARDS. Each card is actions.describe's {key, label, args, confirm, text
    [, type][, url][, screen_only]}."""
    cards: list[dict] = []
    errors: list[str] = []
    for pick in picks if isinstance(picks, list) else []:
        if len(cards) >= MAX_CARDS:
            break
        card, error = _card(ctx, pick)
        if card is None:
            log.info("chat: dropped an action the model picked: %s", error or "no such action")
            if error and error not in errors:
                errors.append(error)
        elif card not in cards:
            cards.append(card)
    return cards, errors


# --- applying ------------------------------------------------------------------------------------------


def run(ctx: Ctx, cards: list[dict], chosen: list[dict]) -> list[dict]:
    """Run the ticked cards, each once, in the cards' order. `chosen`: [{index, typed}] (`typed`: what
    the member typed for a type_name card). Returns [{index, key, label, ok[, error][, text][, url]
    [, once]}]: a refusal is that card's own and does not stop the others; text, url and once are what
    the action says once it is done (actions.outcome)."""
    typed = {c["index"]: c.get("typed") for c in chosen}
    out = []
    for index, card in enumerate(cards):
        if index not in typed:
            continue
        row = {"index": index, "key": card["key"], "label": card["label"], "ok": False}
        if card.get("screen_only"):
            row["error"] = SCREEN_ONLY
        else:
            try:
                args = card.get("args") or {}
                result = actions.run(ctx, card["key"], args, typed=typed[index], source="chat")
                row["ok"] = True
                row.update(actions.outcome(ctx, card["key"], args, result))
            except ActionError as exc:
                row["error"] = exc.message
            except Exception:  # noqa: BLE001 - the turn's other parts are done; this card says it failed
                log.exception("chat: action %s failed", card["key"])
                row["error"] = FAILED
        out.append(row)
    return out
