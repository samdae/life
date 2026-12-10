"""What the apps a member made tell the assistant (life.core.report): one Report for each app the
member sees, read from its spec and records (dates to come, progress, this week). Registered in
routes.py with registry.add_report_provider. docs/impl/22-tools-appkit.md

Not filled yet: the briefing still reads the apps' records itself.
"""

from __future__ import annotations

from life.core.report import Report


def build_all(ctx) -> list[Report]:
    return []
