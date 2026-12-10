"""What 정부 혜택 tells the assistant (life.core.report): its tiles, the due dates, the notices, the
questions it has for the member. Registered in routes.py as APP.report. docs/impl/30-apps-benefits.md

Not filled yet: the briefing still reads the benefits' views itself (tests/test_layers.py KNOWN).
"""

from __future__ import annotations

from life.core.report import Report


def build(ctx) -> Report | None:
    return None
