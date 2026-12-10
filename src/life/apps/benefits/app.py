"""정부 혜택 as the registry knows it. What it offers (report, answer_context) is set in routes.py."""

from __future__ import annotations

from life.core import registry

APP = registry.register(registry.App(key="benefits", name="정부 혜택", icon="🏛️", color="teal", url="/benefits",
                                     order=10))
