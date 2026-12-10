"""What a member does in 정부 혜택, each written once for its screen and for the chat (ground rules, section 4):
marking a benefit, folding a kind of benefit away, answering or skipping a judging question, starting the
daily run now. The API routes of routes.py only pass their request on to these.

docs/impl/30-apps-benefits.md"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from life.apps.benefits import runner, views
from life.apps.benefits.pipeline import classify
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core import config
from life.core.actions import ActionError, Param, action
from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.web import fmt

CLEAR = "clear"  # benefit.state: take the mark off (the screen's API says null)


# --- benefit.state: the member's mark on an item ---------------------------------------------------


def _item(ctx, item_id: int) -> dict:
    item = policy_repo.get_item(ctx.policy, item_id)
    if item is None:
        raise ActionError(404, "그 항목을 찾을 수 없어요.")
    return item


def _mark(ctx, item_id: int, state: str, snooze_days: int | None = None, again_days: int | None = None,
          until: str | None = None) -> tuple[dict, str | None, str | None, str | None]:
    """Check a mark and work out what is kept for it: (the item, the state or None to clear,
    snooze_until, until_day). until: None takes the last day the judging found, "" means no last day."""
    if state != CLEAR and state not in views.STATE_VALUES:
        raise ActionError(400, "알 수 없는 상태예요.")
    item = _item(ctx, item_id)
    snooze_until = until_day = None
    if state == "later":
        days = views.DEFAULT_SNOOZE_DAYS if snooze_days is None else snooze_days
        if not 1 <= days <= views.MAX_SNOOZE_DAYS:
            raise ActionError(400, f"미룰 날수는 1일에서 {views.MAX_SNOOZE_DAYS}일 사이여야 해요.")
        snooze_until = (config.today_local() + timedelta(days=days)).isoformat()
    elif state == "done" and again_days is not None:
        if not 1 <= again_days <= views.MAX_AGAIN_DAYS:
            raise ActionError(400, f"다시 보일 날수는 1일에서 {views.MAX_AGAIN_DAYS}일 사이여야 해요.")
        until_day = (config.today_local() + timedelta(days=again_days)).isoformat()
    elif state == "using":
        if until is None:
            match = benefit_repo.latest_match_for_item(ctx.me, item_id)
            until_day = ((match or {}).get("tags") or {}).get("until")
        elif until:
            until_day = classify.normalize_until(until)
            if until_day is None:
                raise ActionError(400, "끝나는 날은 2027-03-31이나 2027-03처럼 적어 주세요.")
    return item, (None if state == CLEAR else state), snooze_until, until_day


def _describe_state(ctx, args: dict) -> str:
    item, state, snooze_until, until_day = _mark(ctx, **args)
    title = f"'{item['title']}'"
    if state is None:
        return f"{title} 표시 지우기"
    if state == "later":
        return f"{title} {fmt.kdate(snooze_until)}까지 나중으로 미루기"
    if state == "ignored":
        return f"{title} 관심 없음으로 표시"
    if state == "using":
        return f"{title} 쓰는 중으로 표시" + (f" · {fmt.kdate(until_day)}까지" if until_day else "")
    return f"{title} 했다고 표시" + (f" · {fmt.kdate(until_day)}에 다시 보여드려요" if until_day else "")


@action(
    "benefit.state", label="혜택 처리 상태 표시", confirm="card", describe=_describe_state,
    where=lambda ctx, args: f"/items/{args['item_id']}",
    params={
        "item_id": Param("int", "표시할 혜택 항목의 번호"),
        "state": Param("str", "done(신청했거나 다 했음), using(쓰는 중·받는 중: '내 혜택'에 넣음), "
                              "ignored(관심 없음: 브리핑에서 뺌), later(나중에 다시 보기), "
                              f"{CLEAR}(표시 지우기) 중 하나"),
        "snooze_days": Param("int", f"state가 later일 때 며칠 뒤에 다시 보일지. 1~{views.MAX_SNOOZE_DAYS}, "
                                    f"안 주면 {views.DEFAULT_SNOOZE_DAYS}", required=False),
        "again_days": Param("int", "state가 done이고 다음에 또 챙길 일일 때 며칠 뒤에 다시 보일지. "
                                   f"1~{views.MAX_AGAIN_DAYS}, 해마다 하는 일이면 {views.AGAIN_DAYS}. "
                                   "안 주면 다시 보이지 않음", required=False),
        "until": Param("str", "state가 using일 때 언제까지 쓰는지: 2027-03-31, 또는 2027-03(그 달 말일). "
                              "빈 문자열이면 끝나는 날 없음, 안 주면 판정에 적힌 날", required=False),
    },
    help="사용자가 어떤 혜택을 신청했다, 쓰고 있다, 관심 없다, 나중에 보겠다고 하거나 그 표시를 지워 달라고 할 때.")
def set_state(ctx, item_id: int, state: str, snooze_days: int | None = None, again_days: int | None = None,
              until: str | None = None) -> dict:
    _, kept, snooze_until, until_day = _mark(ctx, item_id, state, snooze_days, again_days, until)
    benefit_repo.set_item_state(ctx.me, item_id, kept, snooze_until=snooze_until, until_day=until_day)
    return {"ok": True, "snooze_until": snooze_until, "until": until_day}


# --- benefit.kind_hide: a kind of benefit shown only under 참고 -------------------------------------


def _kind_label(kind: str) -> str:
    if kind not in classify.HIDEABLE_KINDS:
        raise ActionError(400, "접을 수 없는 종류예요.")
    return classify.KIND_LABELS.get(kind, kind)


def _describe_kind(ctx, args: dict) -> str:
    label = _kind_label(args["kind"])
    return f"'{label}' 종류는 참고로만 보기" if args["hidden"] else f"'{label}' 종류 다시 보기"


@action(
    "benefit.kind_hide", label="혜택 종류 참고로만 보기", confirm="card", describe=_describe_kind,
    params={
        "kind": Param("str", "종류: " + ", ".join(f"{k}({classify.KIND_LABELS[k]})"
                                                for k in classify.HIDEABLE_KINDS) + " 중 하나"),
        "hidden": Param("bool", "true면 그 종류를 브리핑 맨 아래 '참고'에만 보이게 접고, false면 다시 보이게 함"),
    },
    help="사용자가 일자리·교육·상담 같은 어떤 종류의 혜택은 안 챙겨도 된다고 하거나, 접어 둔 종류를 다시 "
         "보겠다고 할 때.")
def hide_kind(ctx, kind: str, hidden: bool) -> dict:
    _kind_label(kind)
    return {"ok": True, "hidden": classify.set_kind_hidden(ctx.me, kind, hidden)}


# --- benefit.answer, benefit.dismiss_question: the questions the judging asks ------------------------


def _question(ctx, question_id: int) -> dict:
    question = benefit_repo.get_question(ctx.me, question_id)
    if question is None:
        raise ActionError(404, "그 질문을 찾을 수 없어요.")
    return question


def _answer(ctx, question_id: int, answer: dict) -> tuple[dict, Any]:
    """Check an answer ({"value": ...}, as the screen sends it): (the open question, the value to keep).
    A question on a profile field takes what that field takes; any other takes text."""
    if "value" not in answer:
        raise ActionError(400, "요청 내용을 확인해 주세요.")
    question = _question(ctx, question_id)
    if question["status"] != "open":
        raise ActionError(409, "이미 처리한 질문이에요.")
    value = answer["value"]
    key = question["field_key"]
    if key is not None:
        if key not in fields.FIELD_BY_KEY:
            raise ActionError(400, "이 질문은 지금 답할 수 없어요. 건너뛰기를 눌러 주세요.")
        try:
            value = fields.validate_value(key, value)
        except ValueError as exc:
            raise ActionError(400, str(exc)) from exc
        if value is None:
            raise ActionError(400, "값을 입력해 주세요. 모르면 건너뛰기를 누르세요.")
    else:
        if not isinstance(value, str) or not value.strip():
            raise ActionError(400, "답을 입력해 주세요.")
        value = value.strip()
        if len(value) > views.MAX_QUESTION_CHARS:
            raise ActionError(400, f"{views.MAX_QUESTION_CHARS}자 이내로 입력해 주세요.")
    return question, value


def _say(value: Any) -> str:
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or "없음"
    return str(value)


def _describe_answer(ctx, args: dict) -> str:
    question, value = _answer(ctx, **args)
    return f"질문 '{question['text']}'에 답하기: {_say(value)}"


@action(
    "benefit.answer", label="혜택 질문에 답하기", confirm="card", describe=_describe_answer, where="/questions",
    params={
        "question_id": Param("int", "답할 질문의 번호"),
        "answer": Param("object", '답을 {"value": 값} 꼴로. 값은 글로 적어도 됨: 금액·숫자는 "650,000", '
                                  "예/아니오, 고르는 질문은 보기 그대로, 여러 개는 쉼표로 이어서. 프로필 항목을 "
                                  f"묻지 않는 질문은 글로 된 답({views.MAX_QUESTION_CHARS}자까지)"),
    },
    help="혜택 판정이 물어본 질문(열려 있는 것)에 사용자가 답했을 때. 답은 프로필에 들어가고, 그 답으로 다시 "
         "판정해요.")
def answer_question(ctx, question_id: int, answer: dict) -> dict:
    _, value = _answer(ctx, question_id, answer)
    benefit_repo.answer_question(ctx.me, question_id, value)
    return {"ok": True, "profile_hash": profile_repo.profile_hash(ctx.me)}


@action(
    "benefit.dismiss_question", label="혜택 질문 건너뛰기", confirm="card", where="/questions",
    describe=lambda ctx, args: f"질문 '{_question(ctx, args['question_id'])['text']}' 건너뛰기",
    params={"question_id": Param("int", "건너뛸 질문의 번호")},
    help="혜택 판정이 물어본 질문을 사용자가 모르겠다거나 답하지 않겠다고 할 때. 건너뛴 질문은 다시 묻지 않아요.")
def dismiss_question(ctx, question_id: int) -> dict:
    _question(ctx, question_id)
    benefit_repo.dismiss_question(ctx.me, question_id)
    return {"ok": True}


# --- benefit.run: the daily run, now ---------------------------------------------------------------


ALREADY_RUNNING = "이미 돌고 있어서 새로 시작하지 않았어요."


def _steps(steps: list | None) -> list | None:
    if steps is not None and (not steps or any(s not in views.RUN_STEPS for s in steps)):
        raise ActionError(400, "실행할 단계를 확인해 주세요.")
    return steps


def _describe_run(ctx, args: dict) -> str:
    steps = _steps(args.get("steps"))
    which = ", ".join(views.STEP_LABELS[s] for s in steps) if steps else "모든 단계"
    return f"매일 실행을 지금 시작 ({which})"


@action(
    "benefit.run", label="혜택 매일 실행 지금 시작", confirm="card", describe=_describe_run,
    admin_only=True,  # it spends the model quota of the whole family
    outcome=lambda ctx, args, result: {} if result["started"] else {"text": ALREADY_RUNNING},
    params={
        "steps": Param("list", "일부 단계만 돌릴 때 그 단계들: "
                               + ", ".join(f"{s}({views.STEP_LABELS[s]})" for s in views.RUN_STEPS)
                               + ". 안 주면 전부", required=False),
    },
    help="관리자가 혜택 자료 수집이나 판정을 지금 돌려 달라고 할 때만. 평일 새벽에 저절로 돌고, 도는 동안에는 "
         "채팅 답이 늦어질 수 있어요. 이미 돌고 있으면 시작하지 않아요(started: false).")
def run_now(ctx, steps: list | None = None) -> dict:
    return {"started": runner.start(ctx.me, _steps(steps))}
