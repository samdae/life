"""정부 혜택 as the registry knows it: its place among the apps and the screens the chat can open.
What it offers (report, answer_context, subjects, frame) is set in routes.py."""

from __future__ import annotations

from life.core import registry
from life.core.registry import Page

APP = registry.register(registry.App(
    key="benefits", name="정부 혜택", icon="🏛️", color="teal", url="/benefits", order=10,
    pages=[Page("benefits", "/benefits", "정부 혜택", "정부 혜택 앱 (혜택 목록)"),
           Page("wallet", "/wallet", "내 혜택", "정부 혜택 앱 · 쓰는 중인 혜택"),
           Page("questions", "/questions", "질문", "정부 혜택 앱 · 답을 기다리는 질문"),
           Page("filtered", "/filtered", "걸러낸 것", "정부 혜택 앱 · 걸러낸 것")]))
