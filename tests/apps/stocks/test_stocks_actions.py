"""주식칼럼's actions (life/apps/stocks/actions.py): stocks.trend and stocks.trend_delete as the chat
reaches them (actions.catalog, actions.describe, actions.run with source="chat") and through the route
every action has. Their own two routes are in test_stocks_web.py. docs/impl/35-apps-stocks.md"""

from __future__ import annotations

import pytest

from life.apps.stocks import actions as stock_actions  # registers the two actions (as routes.py does)
from life.core import actions
from life.core.actions import ActionError

XLIFE = {"X-Life": "1"}
BAD_QUERY = "티커나 회사 이름을 40자 안으로 적어 주세요."
TOO_MANY = "찾는 중인 종목이 3개 있어요. 하나가 끝나면 다시 찾아 주세요."
NOT_FOUND = "그 동향을 찾을 수 없어요."
WAIT = "SNS·뉴스와 관련 컬럼을 모아 정리하는 데 3분쯤 걸려요."


@pytest.fixture
def ctx(life_home):
    from life.core.context import Ctx

    with Ctx.for_member(1) as c:
        yield c


@pytest.fixture
def other(life_home):
    """Another member of the family."""
    from life.core.context import Ctx

    with Ctx.for_member(2) as c:
        yield c


def refused(call, *args, **kwargs) -> tuple[int, str]:
    with pytest.raises(ActionError) as caught:
        call(*args, **kwargs)
    return caught.value.status, caught.value.message


def test_the_chat_is_offered_both_actions_with_a_card(ctx):
    rows = {row["key"]: row for row in actions.catalog(ctx)}
    trend, delete = rows["stocks.trend"], rows["stocks.trend_delete"]
    assert (trend["label"], trend["confirm"]) == ("티커 동향 찾기", "card")
    assert (delete["label"], delete["confirm"]) == ("찾아본 종목 지우기", "card")
    assert [(name, p["type"], p["required"]) for name, p in trend["params"].items()] == [
        ("query", "str", True), ("code", "str", False), ("name", "str", False)]
    assert [(name, p["type"], p["required"]) for name, p in delete["params"].items()] == [("trend_id", "int", True)]
    for row in (trend, delete):
        assert row["help"] and "screen_only" not in row
        assert all(p["description"] for p in row["params"].values())
    assert stock_actions.ask_trend is actions.get("stocks.trend").fn
    assert stock_actions.delete_trend is actions.get("stocks.trend_delete").fn


def test_a_trend_is_asked_for_from_the_chat(ctx, other):
    from life.apps.stocks import repo, trend

    card = actions.describe(ctx, "stocks.trend", {"query": "  엔비디아 "})
    assert card == {"key": "stocks.trend", "label": "티커 동향 찾기", "args": {"query": "엔비디아"}, "confirm": "card",
                    "text": f"‘엔비디아’의 최근 30일 동향을 찾아요. {WAIT}"}
    assert repo.list_for(ctx.me, 1) == []                                # the card alone asks for nothing
    made = actions.run(ctx, "stocks.trend", {"query": "  엔비디아 "}, source="chat")
    assert made == {"ok": True, "id": made["id"], "url": f"/stocks/ticker/{made['id']}"}
    assert actions.outcome(ctx, "stocks.trend", {"query": "엔비디아"}, made) == {  # the chat's row leads to it
        "text": "찾기 시작했어요. 3분쯤 뒤에 볼 수 있어요.", "url": made["url"]}
    # the chat is told of it by its number while it is put together, so a sentence can delete it
    assert trend.chat_text(ctx.me, 1).split("\n")[1] == f"- [동향 {made['id']}] 엔비디아: 아직 정리하는 중"
    row = repo.get(ctx.me, made["id"])
    assert (row["member_id"], row["query"], row["name"], row["status"], row["progress"]) == \
        (1, "엔비디아", None, "queued", "기다리는 중이에요")

    # a stock named by its code: the code is what is looked up, the name is shown
    picked = {"query": "삼성", "code": " 005930 ", "name": " 삼성전자 "}
    assert actions.describe(ctx, "stocks.trend", picked)["text"] == f"‘삼성전자(005930)’의 최근 30일 동향을 찾아요. {WAIT}"
    row = repo.get(ctx.me, actions.run(ctx, "stocks.trend", picked, source="chat")["id"])
    assert (row["query"], row["name"]) == ("005930", "삼성전자")
    # a code that is not one: the words are looked up and the name is dropped
    wrong = {"query": "삼성", "code": "<b>", "name": "가짜"}
    assert actions.describe(ctx, "stocks.trend", wrong)["text"].startswith("‘삼성’의 ")
    row = repo.get(ctx.me, actions.run(ctx, "stocks.trend", wrong, source="chat")["id"])
    assert (row["query"], row["name"]) == ("삼성", None)

    # each member has their own three
    assert refused(actions.run, ctx, "stocks.trend", {"query": "MSFT"}, source="chat") == (429, TOO_MANY)
    assert [t["member_id"] for t in repo.list_for(ctx.me, 1)] == [1, 1, 1]
    theirs = actions.run(other, "stocks.trend", {"query": "MSFT"}, source="chat")
    assert repo.get(other.me, theirs["id"])["member_id"] == 2
    # one that is finished no longer counts
    repo.set_values(ctx.me, made["id"], status="done")
    assert actions.run(ctx, "stocks.trend", {"query": "MSFT"}, source="chat")["ok"]


@pytest.mark.parametrize("args, status, message", [
    ({"query": ""}, 400, BAD_QUERY),
    ({"query": "   "}, 400, BAD_QUERY),
    ({"query": "x" * 41}, 400, BAD_QUERY),
    ({"query": "a\tb\x00"}, 400, BAD_QUERY),
    ({}, 400, "요청 내용을 확인해 주세요."),                              # the model left the stock out
    ({"query": 5930}, 400, "요청 내용을 확인해 주세요."),
    ({"query": "NVDA", "code": 5930}, 400, "요청 내용을 확인해 주세요."),
    ({"query": "NVDA", "ticker": "NVDA"}, 400, "요청 내용을 확인해 주세요."),  # a name the action does not have
])
def test_a_trend_that_cannot_be_looked_up_is_refused_before_and_after_the_card(ctx, args, status, message):
    from life.apps.stocks import repo

    assert refused(actions.describe, ctx, "stocks.trend", args) == (status, message)
    assert refused(actions.run, ctx, "stocks.trend", args, source="chat") == (status, message)
    assert repo.list_for(ctx.me, 1) == []


def test_a_trend_is_deleted_from_the_chat_by_its_member_only(ctx, other):
    from life.apps.stocks import repo

    mine = repo.create(ctx.me, 1, "NVDA")
    theirs = repo.create(ctx.me, 2, "005930", "삼성전자")
    card = actions.describe(ctx, "stocks.trend_delete", {"trend_id": mine})
    assert card == {"key": "stocks.trend_delete", "label": "찾아본 종목 지우기", "args": {"trend_id": mine},
                    "confirm": "card",
                    "text": "‘NVDA’ 동향을 지워요. 되돌릴 수 없어요. 아직 정리 중이라 지우면 정리도 멈춰요."}
    repo.set_values(ctx.me, mine, status="done", name="엔비디아")
    assert actions.describe(ctx, "stocks.trend_delete", {"trend_id": mine})["text"] == \
        "‘엔비디아’ 동향을 지워요. 되돌릴 수 없어요."
    assert actions.describe(other, "stocks.trend_delete", {"trend_id": theirs})["text"].startswith("‘삼성전자’ 동향을")

    # someone else's, one that is not there, a number that is not one
    for args, status, message in (({"trend_id": theirs}, 404, NOT_FOUND), ({"trend_id": 999}, 404, NOT_FOUND),
                                  ({"trend_id": str(mine)}, 400, "요청 내용을 확인해 주세요."),
                                  ({}, 400, "요청 내용을 확인해 주세요.")):
        assert refused(actions.describe, ctx, "stocks.trend_delete", args) == (status, message)
        assert refused(actions.run, ctx, "stocks.trend_delete", args, source="chat") == (status, message)
    assert repo.get(ctx.me, mine) and repo.get(ctx.me, theirs)

    assert actions.run(ctx, "stocks.trend_delete", {"trend_id": mine}, source="chat") == {"ok": True}
    assert repo.get(ctx.me, mine) is None and repo.get(ctx.me, theirs) is not None
    assert refused(actions.run, ctx, "stocks.trend_delete", {"trend_id": mine}, source="chat") == (404, NOT_FOUND)
    assert actions.run(other, "stocks.trend_delete", {"trend_id": theirs}, source="chat") == {"ok": True}
    assert repo.get(ctx.me, theirs) is None


def test_a_running_trend_deleted_from_the_chat_stops_its_job(ctx):
    """The worker finds the row gone at its next step and stops, as when the button deletes it."""
    from life.apps.stocks import repo

    tid = actions.run(ctx, "stocks.trend", {"query": "NVDA"}, source="chat")["id"]
    assert repo.claim(ctx.me)["id"] == tid
    assert "정리도 멈춰요" in actions.describe(ctx, "stocks.trend_delete", {"trend_id": tid})["text"]
    actions.run(ctx, "stocks.trend_delete", {"trend_id": tid}, source="chat")
    with pytest.raises(repo.TrendGone):
        repo.set_values(ctx.me, tid, progress="뉴스를 모으는 중이에요")


def test_the_page_and_the_chat_do_the_same_thing(client):
    """What the chat asked for is on the member's pages, and the route every action has runs both."""
    from life.core.context import Ctx

    with Ctx.for_member(1) as ctx:
        made = actions.run(ctx, "stocks.trend", {"query": "NVDA"}, source="chat")
    page = client.get(made["url"])
    assert page.status_code == 200 and "NVDA" in page.text and "data-progress" in page.text
    assert f'data-trend-delete="{made["id"]}"' in client.get("/stocks/ticker").text

    r = client.post("/api/actions/stocks.trend", json={"args": {"query": "TSLA"}}, headers=XLIFE)
    assert r.status_code == 200
    second = r.json()["result"]
    assert r.json() == {"ok": True, "result": {"ok": True, "id": second["id"], "url": f"/stocks/ticker/{second['id']}"}}
    client.post("/api/stocks/trends", json={"query": "AAPL"}, headers=XLIFE)          # the third, from the page
    for url, body in (("/api/actions/stocks.trend", {"args": {"query": "MSFT"}}), ("/api/stocks/trends", {"query": "MSFT"})):
        r = client.post(url, json=body, headers=XLIFE)
        assert (r.status_code, r.json()) == (429, {"error": TOO_MANY})
    r = client.post("/api/actions/stocks.trend", json={"args": {"query": "x" * 41}}, headers=XLIFE)
    assert (r.status_code, r.json()) == (400, {"error": BAD_QUERY})

    r = client.post("/api/actions/stocks.trend_delete", json={"args": {"trend_id": second["id"]}}, headers=XLIFE)
    assert (r.status_code, r.json()) == (200, {"ok": True, "result": {"ok": True}})
    r = client.post("/api/actions/stocks.trend_delete", json={"args": {"trend_id": second["id"]}}, headers=XLIFE)
    assert (r.status_code, r.json()) == (404, {"error": NOT_FOUND})
    with Ctx.for_member(1) as ctx:                                                    # the page's trend, from the chat
        assert actions.run(ctx, "stocks.trend_delete", {"trend_id": made["id"]}, source="chat") == {"ok": True}
    assert client.get(made["url"]).status_code == 404


def test_an_action_done_is_told_to_whoever_listens(ctx):
    from life.core import events

    heard = []
    stop = events.on("action", heard.append)
    try:
        tid = actions.run(ctx, "stocks.trend", {"query": "NVDA"}, source="chat")["id"]
        refused(actions.run, ctx, "stocks.trend", {"query": ""}, source="chat")          # a refusal tells nobody
        actions.run(ctx, "stocks.trend_delete", {"trend_id": tid}, source="chat")
    finally:
        stop()
    assert [(e.member_id, e.data) for e in heard] == [(1, {"key": "stocks.trend"}), (1, {"key": "stocks.trend_delete"})]
