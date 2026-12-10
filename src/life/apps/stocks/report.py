"""What 주식칼럼 tells the assistant (life.core.report): the trends being looked into and the ones just
done, and what the chat may know of them. Registered in routes.py as APP.report. docs/impl/35-apps-stocks.md

Not filled yet: the chat still reads the trends itself (tests/test_layers.py KNOWN).
"""

from __future__ import annotations

from life.core.report import Report


def build(ctx) -> Report | None:
    return None
