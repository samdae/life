"""What the apps wait to hear from the member (life.core.report.Question, a part of each app's
report), as far as the chat goes: the model reads the open questions, the member's own words answer
them, the page counts them. docs/impl/41-assistant-chat.md

The chat does not know which app asked: a question names the action that answers it, and the
answer goes through that action like a press on the app's own screen.
"""

from __future__ import annotations

import logging

from life.core import actions, registry

log = logging.getLogger("life.pipeline")


def of_reports(reports: list) -> list[dict]:
    """The open questions of these reports, each app's newest first: {id, text, field_key, action}.
    The chat's reply names a question by its number alone, so one whose number an earlier app's
    question has is left out."""
    out: dict[int, dict] = {}
    for report in reports:
        for q in report.questions:
            if q.id in out:
                log.warning("question %s of %s has the number of another app's question", q.id, report.app.key)
                continue
            out[q.id] = {"id": q.id, "text": q.text, "field_key": q.field_key or None, "action": q.action}
    return list(out.values())


def open_questions(ctx) -> list[dict]:
    """The questions that wait for an answer, as the apps report them now."""
    return of_reports(registry.reports(ctx))


def answer(ctx, question_id: int, text: str, questions: list[dict] | None = None) -> bool:
    """Answer an open question with the member's words, through its app's action. False when it is
    gone, has been answered since, or its app refuses the answer. `questions`: the open ones, when
    the caller has them already."""
    if questions is None:
        questions = open_questions(ctx)
    question = next((q for q in questions if q["id"] == question_id), None)
    if question is None or not question["action"]:
        return False
    try:
        actions.run(ctx, question["action"], {"question_id": question_id, "answer": {"value": text}},
                    source="chat")
    except actions.ActionError as exc:
        log.info("chat: answer to question %s refused: %s", question_id, exc)
        return False
    return True
