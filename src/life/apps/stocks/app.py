"""주식칼럼 as the registry knows it. What it offers (report) is set in routes.py."""

from __future__ import annotations

from life.core import registry

APP = registry.register(registry.App(key="stocks", name="주식칼럼", icon="📈", color="blue", url="/stocks", order=20))
