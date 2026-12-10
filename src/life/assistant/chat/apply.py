"""Applying what the member ticked on a finished turn, and dropping an app it proposed.
docs/impl/41-assistant-chat.md

A turn is applied once. Only what was ticked is done: profile values, answers to open questions,
records (new, changed, removed), the app (made or changed, with its code and starter records),
finishing a project, and the action cards (cards.py), each of which says for itself whether it was
done. What was done is kept on the turn (chat_turns.applied).
"""

from __future__ import annotations

from typing import Any

from life.assistant.builder import session as engine_session
from life.assistant.chat import cards, waiting
from life.assistant.chat import repo as chat_repo
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.tools.appkit import code as app_code
from life.tools.appkit import finish as app_finish
from life.tools.appkit import repo as app_repo
from life.tools.appkit import screen as app_screen
from life.tools.appkit import spec as app_spec
from life.tools.appkit import store as app_store


class ChatStateError(ValueError):
    """The turn cannot be applied: not finished, or applied before."""


def discard_build(me_conn, turn_id: int) -> dict:
    """만들기 취소: drop the app a finished turn proposed (its preview goes with it). The turn's
    other proposals stay to apply. Returns what was dropped."""
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    if turn is None:
        raise KeyError(turn_id)
    reply = turn.get("reply") or {}
    build = reply.get("build")
    if turn["status"] != "done" or turn.get("applied") is not None or not build:
        raise ChatStateError("이미 만들었거나 취소한 앱이에요.")
    spec = build.get("spec") or {}
    dropped = {"name": spec.get("name") or "앱", "icon": spec.get("icon") or "", "app_id": build.get("app_id")}
    chat_repo.set_chat_reply(me_conn, turn_id, {**reply, "build": None, "build_discarded": dropped})
    return dropped


def _apply_values(me_conn, reply: dict, chosen: set[str]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for v in reply.get("values") or []:
        if v["field"] in chosen and v["field"] in fields.FIELD_BY_KEY:
            try:
                value = fields.validate_value(v["field"], v["value"])
            except ValueError:
                continue
            if value is not None:
                values[v["field"]] = value
    if values:
        profile_repo.set_profile_values(me_conn, values, source="chat")
    return values


def _apply_records(me_conn, reply: dict, chosen: set[int]) -> tuple[list[int], list[int], list[int]]:
    """(ids added, changed, removed). A record whose app is over, or that is gone since, is skipped."""
    recorded, changed, removed = [], [], []
    for index, rec in enumerate(reply.get("records") or []):
        if index not in chosen:
            continue
        app = app_repo.get_app(me_conn, rec["app_id"])
        if app is None or app["status"] != "active":
            continue
        action = rec.get("action") or "add"
        if action == "add":
            try:
                saved = app_store.add(me_conn, app, rec.get("collection") or app_spec.MAIN, rec["values"])
            except app_spec.SpecError:
                continue
            recorded.append(saved["id"])
            continue
        record = app_repo.get_record(me_conn, rec.get("record_id"))
        if record is None or record["app_id"] != app["id"]:
            continue  # gone since: nothing to change or remove
        if action == "change":
            try:
                app_store.update(me_conn, app, record, rec["values"], merge=True)
            except app_spec.SpecError:
                continue
            changed.append(record["id"])
        elif action == "remove":
            app_repo.delete_record(me_conn, record["id"])
            removed.append(record["id"])
    return recorded, changed, removed


def _apply_build(me_conn, plan: dict, *, seed: bool, shared: bool | None) -> tuple[int | None, int]:
    """(the app's id, starter records added): the proposed app made, or the app it changes changed."""
    app_id = None
    seeded = 0
    spec = app_spec.validate_spec(plan["spec"])
    screen = app_screen.check_screen(plan["screen"]) if plan.get("screen") else None
    if plan.get("app_id") is not None:
        app = app_repo.get_app(me_conn, plan["app_id"])
        if app is not None and app["status"] == "active":
            app_repo.update_app(me_conn, app["id"], spec, screen)
            app_id = app["id"]
    else:
        app_id = app_repo.create_app(me_conn, spec, screen,
                                    shared=bool(plan.get("shared")) if shared is None else shared)
    if app_id is not None:  # the app's source: the code, and copies of its spec and screen (git keeps each)
        app_code.save(app_id, code=plan.get("code") or None, spec=spec, screen=screen,
                      message="고침" if plan.get("app_id") is not None else "만듦")
        engine_session.remember(app_id, plan)  # made by Claude Code: a later change resumes its session
    if app_id is not None and seed:
        seeded = app_store.add_seed(me_conn, app_id, plan.get("seed") or [])
    return app_id, seeded


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def ticked(data: Any) -> dict | None:
    """The body of an apply request as apply_turn's arguments, or None when it is not in shape:
    {fields: [key], questions: [id], records: [index], build, seed, finish, shared,
    actions: [{index, typed}]}, every key optional."""
    if not isinstance(data, dict):
        return None
    keys, questions, records = data.get("fields", []), data.get("questions", []), data.get("records", [])
    build, seed, finish = data.get("build", False), data.get("seed", True), data.get("finish", False)
    shared, actions = data.get("shared"), data.get("actions", [])
    if (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
            or not isinstance(questions, list) or not isinstance(records, list)
            or not all(_is_int(q) for q in questions) or not all(_is_int(r) for r in records)
            or not isinstance(build, bool) or not isinstance(seed, bool) or not isinstance(finish, bool)
            or not (shared is None or isinstance(shared, bool))
            or not isinstance(actions, list)
            or not all(isinstance(a, dict) and _is_int(a.get("index"))
                       and (a.get("typed") is None or isinstance(a.get("typed"), str)) for a in actions)):
        return None
    return {"field_keys": keys, "question_ids": questions, "record_indexes": records, "build": build,
            "seed": seed, "finish": finish, "shared": shared,
            "actions": [{"index": a["index"], "typed": a.get("typed")} for a in actions]}


def apply_turn(me_conn, turn_id: int, *, field_keys: list[str], question_ids: list[int],
               record_indexes: list[int], build: bool, seed: bool = True, finish: bool = False,
               shared: bool | None = None, actions: list[dict] | None = None) -> dict:
    """Apply the values, answers, records (new, changed, removed) and app (with its starter
    records when `seed`) of a finished turn that the owner ticked, and finish the project when
    `finish`. A new app is shared with the family as `shared` says, else as the plan guessed.
    `actions`: the ticked action cards, [{index, typed}] (`typed`: the name the member typed for a
    type_name card); they run last, and one that is refused does not undo the rest."""
    chosen_questions = set(question_ids)
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    if turn is None:
        raise KeyError(turn_id)
    if turn["status"] != "done" or turn.get("applied") is not None:
        raise ChatStateError("이미 적용했거나 아직 답이 없는 대화예요.")
    reply = turn.get("reply") or {}

    values = _apply_values(me_conn, reply, set(field_keys))

    answered = []
    ticked = [a for a in reply.get("answers") or [] if a["question_id"] in chosen_questions]
    if ticked:
        with cards.ctx_of(me_conn, turn.get("member_id")) as ctx:
            open_now = waiting.open_questions(ctx)
            answered = [a["question_id"] for a in ticked
                        if waiting.answer(ctx, a["question_id"], a["answer"], open_now)]

    recorded, changed, removed = _apply_records(me_conn, reply, set(record_indexes))

    finished = None
    end = reply.get("finish")
    if finish and end and app_finish.apply(me_conn, end["app_id"], end):
        finished = end["app_id"]

    app_id, seeded = None, 0
    plan = reply.get("build")
    if build and plan:
        app_id, seeded = _apply_build(me_conn, plan, seed=seed, shared=shared)

    ran: list[dict] = []
    if actions and reply.get("actions"):
        with cards.ctx_of(me_conn, turn.get("member_id")) as ctx:
            ran = cards.run(ctx, reply["actions"], actions)

    # what an action said for this one time (`once`: an invitation link) is the answer's, never kept
    kept = [{name: value for name, value in row.items() if name != "once"} for row in ran]
    chat_repo.mark_chat_applied(me_conn, turn_id, {"fields": sorted(values), "questions": answered,
                                                  "records": recorded, "changed": changed, "removed": removed,
                                                  "app_id": app_id, "seeded": seeded, "finished": finished,
                                                  "actions": kept})
    return {"saved": len(values), "answered": len(answered), "recorded": len(recorded),
            "changed": len(changed), "removed": len(removed), "app_id": app_id, "seeded": seeded,
            "finished": finished, "actions": ran, "profile_hash": profile_repo.profile_hash(me_conn)}
