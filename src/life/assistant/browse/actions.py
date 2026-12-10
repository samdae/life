"""브라우저로 해 주기, written once for the screen and the chat (life.core.actions): giving the assistant
a task to do in a browser, stopping it and deleting it. docs/impl/47-assistant-browse.md"""

from __future__ import annotations

from life.assistant.browse import agent, repo
from life.core.actions import ActionError, Param, action
from life.tools.toolkit import browser

MAX_WAITING = 2  # tasks one member may have queued or running at once
NOT_FOUND = "그 브라우저 일을 찾을 수 없어요."
NOT_INSTALLED = "브라우저 도구(Playwright)가 이 PC에 설치되어 있지 않아요. 관리자에게 알려 주세요."


def _clean(goal, url) -> tuple[str, str | None]:
    goal = " ".join(str(goal or "").split())
    if len(goal) < 2 or len(goal) > agent.GOAL_CHARS:
        raise ActionError(400, f"무엇을 해 드릴지 {agent.GOAL_CHARS}자 안으로 적어 주세요.")
    url = str(url or "").strip() or None
    if url:
        if "://" not in url:
            url = "https://" + url
        try:
            url = browser.safe_url(url)
        except browser.BrowserError as exc:
            raise ActionError(400, str(exc)) from None
    return goal, url


def _describe_start(ctx, args: dict) -> str:
    goal, url = _clean(args.get("goal"), args.get("url"))
    where = f" {url}에서 시작해요." if url else ""
    return (f"브라우저로 이 일을 해요: ‘{goal}’.{where} 몇 분 걸리고, 끝나면 알려 드려요. "
            "로그인·결제·주문·신청 제출·보내기는 하지 않고 그 앞에서 멈춰요.")


@action("browse.start", label="브라우저로 해 주기", confirm="card",
        params={"goal": Param("str", "브라우저에서 할 일을 사용자의 말 그대로 구체적으로. 예: 'OO치과 토요일 진료 시간 찾기', "
                                     "'다이슨 V15 최저가 세 곳 비교'. 500자까지"),
                "url": Param("str", "시작할 웹 주소. 사용자가 사이트를 말했을 때만 넣고, 모르면 뺀다", required=False)},
        describe=_describe_start,
        outcome=lambda ctx, args, result: {"text": "시작했어요. 끝나면 알려 드릴게요.", "url": result["url"]},
        help="인터넷에서 무언가를 찾아보거나 웹사이트에서 확인해 달라고 할 때 고른다(진료 시간, 예약 가능한 날, 가격 비교, "
             "공지 확인 같은 일). life가 서버의 브라우저를 열어 몇 분 동안 스스로 찾아본 뒤 결과를 알려 준다. 로그인, 결제, "
             "주문, 신청서 제출, 글 올리기, 보내기는 하지 않고 그 앞에서 멈춰 사용자에게 넘긴다. 채팅에서 이미 아는 것으로 "
             "답할 수 있으면 고르지 않는다. 한 사람이 한 번에 2개까지 맡길 수 있다.")
def start(ctx, goal: str, url: str | None = None) -> dict:
    """A task for the browse worker. {ok, id, url}."""
    goal, url = _clean(goal, url)
    if not browser.installed():
        raise ActionError(503, NOT_INSTALLED)
    waiting = [t for t in repo.list_for(ctx.me, ctx.member_id, limit=10) if t["status"] in repo.WAITING]
    if len(waiting) >= MAX_WAITING:
        raise ActionError(429, f"하는 중인 브라우저 일이 {MAX_WAITING}개 있어요. 하나가 끝나면 다시 맡겨 주세요.")
    task_id = repo.create(ctx.me, ctx.member_id, goal, url)
    return {"ok": True, "id": task_id, "url": f"/browse/{task_id}"}


def _own(ctx, task_id: int) -> dict:
    row = repo.get(ctx.me, task_id)
    if row is None or row["member_id"] != ctx.member_id:
        raise ActionError(404, NOT_FOUND)
    return row


@action("browse.stop", label="브라우저 일 멈추기", confirm="none",
        params={"task_id": Param("int", "멈출 브라우저 일의 번호(id)")},
        describe=lambda ctx, args: f"‘{_own(ctx, args['task_id'])['goal']}’ 일을 멈춰요.",
        help="하는 중인 브라우저 일을 그만하라고 할 때 고른다. 그 사람 것만 멈출 수 있다.")
def stop(ctx, task_id: int) -> dict:
    _own(ctx, task_id)
    if not repo.stop(ctx.me, ctx.member_id, task_id):
        raise ActionError(409, "이미 끝난 일이에요.")
    return {"ok": True}


@action("browse.delete", label="브라우저 일 지우기", confirm="card",
        params={"task_id": Param("int", "지울 브라우저 일의 번호(id)")},
        describe=lambda ctx, args: f"‘{_own(ctx, args['task_id'])['goal']}’ 일과 그 기록을 지워요. 되돌릴 수 없어요.",
        help="브라우저 일 하나를 기록째 지워 달라고 할 때 고른다. 하는 중이면 멈춘다. 되돌릴 수 없다.")
def delete(ctx, task_id: int) -> dict:
    _own(ctx, task_id)
    repo.delete(ctx.me, ctx.member_id, task_id)
    return {"ok": True}
