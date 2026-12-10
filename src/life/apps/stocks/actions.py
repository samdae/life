"""What can be done in 주식칼럼, written once for the screen and the chat (life.core.actions): asking
for a stock's trend and deleting one. docs/impl/35-apps-stocks.md

routes.py imports this module, which registers the actions, and its two POST routes run them. Every
check is in here, so a button, `POST /api/actions/<key>` and a card in the chat are refused alike.
"""

from __future__ import annotations

from life.apps.stocks import repo, symbols
from life.core.actions import ActionError, Param, action

MAX_WAITING = 3  # trends one member may have queued or running at once
NOT_FOUND = "그 동향을 찾을 수 없어요."


def _asked(query: str, code: str | None, name: str | None) -> tuple[str, str | None]:
    """(what is looked up, the name shown or None) from the words typed and, for a stock picked from
    the suggestions, its code and name. ActionError(400) when the words cannot be looked up."""
    query = " ".join(query.split())
    if not query or len(query) > symbols.MAX_QUERY or not query.isprintable():
        raise ActionError(400, f"티커나 회사 이름을 {symbols.MAX_QUERY}자 안으로 적어 주세요.")
    # a stock picked from the suggestions: its code is what is looked up, its name is shown
    picked = isinstance(code, str) and symbols.CODE.match(code.strip() or "-")
    name = " ".join(name.split())[:symbols.MAX_QUERY] if picked and isinstance(name, str) else ""
    if name and not name.isprintable():
        name = ""
    return (code.strip() if picked else query), (name or None)


def _describe_trend(ctx, args: dict) -> str:
    lookup, name = _asked(args["query"], args.get("code"), args.get("name"))
    stock = f"{name}({lookup})" if name else lookup
    return f"‘{stock}’의 최근 30일 동향을 찾아요. SNS·뉴스와 관련 컬럼을 모아 정리하는 데 3분쯤 걸려요."


@action("stocks.trend", label="티커 동향 찾기", confirm="card",
        params={"query": Param("str", "찾을 종목의 이름이나 티커. 예: 삼성전자, 엔비디아, NVDA, 005930. 40자까지. "
                                      "이것만 넣으면 life가 종목을 찾는다"),
                "code": Param("str", "종목 코드 (예: 005930, NVDA). 화면의 추천 목록에서 고른 종목일 때 쓰는 값이라, "
                                     "코드를 확실히 알 때만 넣고 모르면 뺀다", required=False),
                "name": Param("str", "code를 넣을 때 그 종목의 이름 (예: 삼성전자). code가 없으면 뺀다",
                              required=False)},
        describe=_describe_trend,
        outcome=lambda ctx, args, result: {"text": "찾기 시작했어요. 3분쯤 뒤에 볼 수 있어요.", "url": result["url"]},
        help="어떤 종목의 요즘 동향이나 분위기를 새로 알아봐 달라고 할 때 고른다. 최근 30일 SNS·뉴스와 관련 컬럼을 "
             "모아 정리하는 데 3분쯤 걸리고, 끝나면 주식칼럼의 티커 화면(결과의 url)에서 본다. 한 사람이 한 번에 "
             "3개까지 찾을 수 있다. 주가를 맞히거나 사고팔 때를 알려 주는 일이 아니다.")
def ask_trend(ctx, query: str, code: str | None = None, name: str | None = None) -> dict:
    """A ticker or a name to look into: one row queued for the trend worker. {ok, id, url}."""
    lookup, shown = _asked(query, code, name)
    waiting = [t for t in repo.list_for(ctx.me, ctx.member_id, limit=10) if t["status"] in repo.WAITING]
    if len(waiting) >= MAX_WAITING:
        raise ActionError(429, f"찾는 중인 종목이 {MAX_WAITING}개 있어요. 하나가 끝나면 다시 찾아 주세요.")
    trend_id = repo.create(ctx.me, ctx.member_id, lookup, shown)
    return {"ok": True, "id": trend_id, "url": f"/stocks/ticker/{trend_id}"}


def _describe_delete(ctx, args: dict) -> str:
    row = repo.get(ctx.me, args["trend_id"])
    if row is None or row["member_id"] != ctx.member_id:
        raise ActionError(404, NOT_FOUND)
    line = f"‘{row.get('name') or row['query']}’ 동향을 지워요. 되돌릴 수 없어요."
    return line + (" 아직 정리 중이라 지우면 정리도 멈춰요." if row["status"] in repo.WAITING else "")


@action("stocks.trend_delete", label="찾아본 종목 지우기", confirm="card",
        params={"trend_id": Param("int", "지울 동향의 번호(id). 그 사람이 찾아본 종목 목록에 있는 것만 된다")},
        describe=_describe_delete,
        help="찾아본 종목의 동향 하나를 지워 달라고 할 때 고른다. 그 사람 것만 지울 수 있고 되돌릴 수 없다. "
             "아직 정리 중인 것을 지우면 정리도 멈춘다. 동향의 번호를 모르면 고르지 않는다.")
def delete_trend(ctx, trend_id: int) -> dict:
    """찾아본 종목 지우기: the member's own trend, whatever its state (a running one stops). {ok}."""
    if not repo.delete(ctx.me, ctx.member_id, trend_id):
        raise ActionError(404, NOT_FOUND)
    return {"ok": True}
