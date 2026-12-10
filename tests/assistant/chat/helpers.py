"""What the chat's tests share: a model answer with every key the schema asks for, a profile value
as the model writes it, and one turn run through the worker. (App specs and a build plan are the
builder's: tests/assistant/builder/helpers.py.)"""

from __future__ import annotations

import json

from life.assistant.chat import chat
from life.assistant.chat import repo as chat_repo


def answer(**over) -> dict:
    data = {"reply": "알겠어요.", "values": [], "answers": [], "ask": None, "open": None, "records": [],
            "build": None, "finish": None, "lookup": None, "actions": []}
    data.update(over)
    return data


def value(field, v, quote):
    return {"field": field, "value_json": json.dumps(v, ensure_ascii=False), "quote": quote}


def run_turn(me_conn, message, fp, *, through_plan=True):
    """One turn; a new app's 기획서 is confirmed (만들기) and the turn that makes it is returned."""
    turn_id = chat_repo.create_chat_turn(me_conn, message)
    assert chat.process_next(fp) is True
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    if through_plan and (turn.get("reply") or {}).get("build_plan"):
        made = chat_repo.create_chat_turn(me_conn, chat.PLAN_CONFIRM, plan_turn=turn_id)
        assert chat.process_next(fp) is True
        return chat_repo.get_chat_turn(me_conn, made)
    return turn
