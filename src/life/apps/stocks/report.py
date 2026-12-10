"""What 주식칼럼 tells the assistant (life.core.report). For now only what the chat should know: how
to use the trends the member looked into lately, and a line for each with its number. It draws nothing
on the home or in the briefing (Report.shows() is false). Registered in routes.py as APP.report.
docs/impl/35-apps-stocks.md
"""

from __future__ import annotations

from life.apps.stocks import trend
from life.apps.stocks.app import APP
from life.core.report import AppRef, Report


def build(ctx) -> Report:
    return Report(app=AppRef.of(APP), context=trend.chat_text(ctx.me, ctx.member_id))
