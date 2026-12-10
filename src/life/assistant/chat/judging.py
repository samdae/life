"""The benefits app's open questions, as far as the chat goes: the model reads them, the member's
own words answer them, the page counts them. docs/impl/41-assistant-chat.md

The one place a turn reads another app's tables ("assistant.chat -> apps.benefits" in KNOWN,
tests/test_layers.py). The registry takes its place.
"""

from __future__ import annotations

from life.apps.benefits.repo import member as benefit_repo


def open_questions(me_conn) -> list[dict]:
    """The questions that wait for an answer, newest first: {id, text, field_key, ...}."""
    return benefit_repo.list_questions(me_conn, status="open")


def answer(me_conn, question_id: int, text: str) -> bool:
    """Fill in an open question. False when it is gone or has been answered since."""
    q = benefit_repo.get_question(me_conn, question_id)
    if q is None or q["status"] != "open":
        return False
    benefit_repo.answer_question(me_conn, q["id"], text)
    return True
