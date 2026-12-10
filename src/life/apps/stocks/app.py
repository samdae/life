"""주식칼럼 as the registry knows it: its place among the apps and the screens the chat can open.
What it offers (report) is set in routes.py.

docs/impl/35-apps-stocks.md"""

from __future__ import annotations

from life.core import registry
from life.core.registry import Page

APP = registry.register(registry.App(
    key="stocks", name="주식칼럼", icon="📈", color="blue", url="/stocks", order=20,
    pages=[Page("stocks", "/stocks", "주식칼럼", "주식칼럼 앱 · 메르 컬럼과 GANT 해석 (찾기·태그)"),
           Page("stocks_ticker", "/stocks/ticker", "티커 동향",
                "주식칼럼 앱 · 티커를 넣으면 SNS·뉴스·컬럼을 모아 동향을 정리")]))
