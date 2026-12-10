"""주식칼럼's ticker pages pressed in Chromium (ui/stocks_ticker.page.tsx, stocks_trend.page.tsx):
a stock picked from the suggestions is asked for after "이 종목이 맞아요?", and a trend is deleted from
the list or from its own page."""

from __future__ import annotations

from tests.support.web import XLIFE

DIALOG_OK = ".lu-dialog-actions button:last-child"


def test_a_picked_stock_is_asked_for_after_the_question(client, monkeypatch):
    from life.apps.stocks import symbols

    items = [{"code": "005930", "name": "삼성전자", "market": "코스피", "nation": "KOR"}]
    monkeypatch.setattr(symbols, "suggest", lambda q: items)

    def work(page):
        page.locator("#trend-q").press_sequentially("삼성")
        page.locator("#trend-suggest li", has_text="삼성전자").wait_for()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")  # picks the one marked
        assert page.input_value("#trend-q") == "삼성전자"
        page.locator("[data-trend-form] button[type=submit]").click()
        page.locator(".lu-dialog", has_text="삼성전자 (005930 · 코스피)").wait_for()
        page.locator(DIALOG_OK).click()
        page.wait_for_url("**/stocks/ticker/*")
        page.locator("[data-progress]").wait_for()

    html = client.use("/stocks/ticker", work)
    assert "삼성전자" in html and "‘005930’로 찾았어요" in html  # picked: looked up by its code


def test_a_trend_is_deleted_from_the_list_and_from_its_page(client):
    first = client.post("/api/stocks/trends", json={"query": "NVDA"}, headers=XLIFE).json()
    second = client.post("/api/stocks/trends", json={"query": "TSLA"}, headers=XLIFE).json()

    def from_list(page):
        page.locator(f'button[data-trend-delete="{first["id"]}"]').click()
        page.locator(".lu-dialog", has_text="아직 정리 중이라 지우면 정리도 멈춰요.").wait_for()
        page.locator(DIALOG_OK).click()
        page.locator(f'[data-key="trend-{first["id"]}"]').wait_for(state="detached")

    html = client.use("/stocks/ticker", from_list)
    assert "TSLA" in html and client.get(first["url"]).status_code == 404

    def from_page(page):
        page.locator("button[data-trend-delete]").click()
        page.locator(DIALOG_OK).click()
        page.wait_for_url("**/stocks/ticker")
        page.locator(".empty", has_text="아직 찾아본 종목이 없어요").wait_for()

    client.use(second["url"], from_page)
    assert client.get(second["url"]).status_code == 404
