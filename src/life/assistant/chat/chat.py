"""The home chat, by the names the rest of life knows it by. docs/impl/41-assistant-chat.md

One message, one model call (mid). The answer carries everything the message asked for at once:
a reply, profile values and answers to open questions (each with the owner's own words as its
quote), a question for the ask worker, a screen to open, records for the owner's apps, and a
request to make or change an app, which goes to the builder (life.assistant.builder).

Records can be added, changed or removed by words ("드레스 투어 끝났어"), and a project can be
finished: a summary call (mid) writes up its records around the numbers code works out, and
applying it archives the app with that summary. Archived and deleted apps are in the prompt too,
so the owner can still ask about them; their records come in only when the talk names them.
A question the prompt's records cannot answer (older records, totals over a period, a past app)
asks for a lookup (life.assistant.chat.lookup): every record of every app the member sees, searched
in code and read by the model, wider and wider before it asks the member where it was.

Nothing changes on its own: values, answers, records, apps and finishing are proposals the
owner ticks and applies (an app after a live preview). A quote that is not in what the owner
wrote drops its proposal, so the model cannot make values up.

The work is in the modules beside this one, one job each:

    turn.py      one turn, from the message to the reply that is kept (reply_to)
    material.py  what the prompt is made of
    clean.py     checking what the model answered
    apply.py     applying what the member ticked (apply_turn), dropping a proposed app
    worker.py    the threads that answer waiting turns, 멈추기, the push when a build is done
    page.py      what the chat page shows
    judging.py   the benefits app's open questions (the one crossing into an app)
    lookup.py, attach.py, ask.py, repo.py

This module only gathers their names, so `from life.assistant.chat import chat` keeps working for
callers and tests in other folders.
"""

from __future__ import annotations

from life.assistant.builder.plan import MAX_QUESTIONS, MAX_ROUNDS, PLAN_CONFIRM, SKIP_QUESTIONS, family_text  # noqa: F401
from life.assistant.builder.stages import (BUILD_STAGES, BUILD_STEPS, PROGRESS_CODE, PROGRESS_CODE_FIX,  # noqa: F401
                                           PROGRESS_FIX, PROGRESS_PLAN, PROGRESS_SCREEN, build_stage, elapsed_text)
from life.assistant.chat.apply import ChatStateError, apply_turn, discard_build  # noqa: F401
from life.assistant.chat.clean import MAX_ANSWER_CHARS, MAX_RECORDS, RECORD_ACTIONS  # noqa: F401
from life.assistant.chat.material import PRIORITY_FIELDS, TARGET_HINTS, TARGETS, past_apps_text  # noqa: F401
from life.assistant.chat.turn import LOOKUP_FAILED, MAX_MESSAGE_CHARS, PROGRESS_FINISH  # noqa: F401
from life.assistant.chat.turn import build_from_plan, reply_to, submit_message  # noqa: F401
from life.assistant.chat.turn import empty_reply as _empty_reply  # noqa: F401
from life.assistant.chat.worker import CHAT_WORKERS, _running, process_next, start_worker, stop_turn, stop_worker  # noqa: F401
from life.core.profile.text import dictionary_text, display_value  # noqa: F401
from life.tools.appkit.describe import APP_TEXT_CHARS, RECORDS_IN_PROMPT, apps_text  # noqa: F401
