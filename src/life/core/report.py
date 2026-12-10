"""The report: what an app tells the assistant, in one shape for every app.

An app does not draw its part of the home, the briefing or the morning push. It hands over data in
this shape (its report.py, registered as registry.App.report; the apps a member made are reported by
life.tools.appkit.report) and the assistant's templates (life/assistant/briefing/templates/_report.html) draw every app the
same way. docs/impl/40-assistant-briefing.md, docs/REFACTOR.md 3.

    def build(ctx) -> Report:
        return Report(app=AppRef.of(APP), tiles=[Tile("확인할 혜택", 3, "/benefits", "warn")], ...)

Dates are ISO text ("2026-12-10"). Every url is a path inside life.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AppRef:
    """Which app reports. key is the registry key of a built-in app, "app<id>" for one a member made."""

    key: str
    name: str
    icon: str = "📋"
    color: str = "green"
    url: str = ""

    @classmethod
    def of(cls, app) -> "AppRef":
        """From a registry.App."""
        return cls(key=app.key, name=app.name, icon=app.icon, color=app.color, url=app.url)


@dataclass
class Tile:
    """A number with a name (the app's head, a home widget)."""

    label: str
    value: int | str
    url: str = ""
    tone: str = ""            # "" | "warn" | "ok" | "blue": the colour of the number


@dataclass
class Coming:
    """Something on a date (다가오는 일; the morning push says the ones of today and tomorrow)."""

    key: str                  # stays the same for the same thing on the same date (확인 hides by it)
    date: str
    title: str
    url: str
    source: str = ""          # where it is from, under the title; the app's name when empty
    icon: str = ""            # the app's icon when empty


@dataclass
class Notice:
    """Something the member should know (a fixed notice of the briefing)."""

    kind: str                 # the app's own word for it ("new", "changed", "ending", "done", ...)
    title: str
    body: str = ""
    url: str = ""
    due: str | None = None
    level: int = 2            # 1: say it first and in the push, 2: in the briefing, 3: only in the app
    badge: str = ""           # a short word on the row ("새로", "바뀜")
    tone: str = ""            # the badge's colour: "" | "ok" | "warn" | "blue" | "gray" | "danger"
    key: str = ""             # stays the same for the same notice (not to say it twice)


@dataclass
class Progress:
    """How far a project is (the home's ring, the weekly notice)."""

    done: int
    total: int
    label: str = ""
    next: Coming | None = None


@dataclass
class Idea:
    """Something the assistant might bring up by itself (life.assistant.suggest picks among them)."""

    topic: str
    title: str
    body: str = ""
    facts: list[str] = field(default_factory=list)
    score: float = 0.0
    say: str = ""             # what to put in the chat box when the member takes it up
    url: str = ""


@dataclass
class Report:
    app: AppRef
    tiles: list[Tile] = field(default_factory=list)
    coming: list[Coming] = field(default_factory=list)
    notices: list[Notice] = field(default_factory=list)
    progress: Progress | None = None
    ideas: list[Idea] = field(default_factory=list)
    context: str = ""         # a few lines for the chat: what this app holds for the member right now
    badge: int = 0            # the number on the app's icon at home
    badge_label: str = ""     # what the number means, for screen readers ("질문 2개")
    extra: dict = field(default_factory=dict)   # what one template needs beyond this (kept small, named in the chapter doc)

    def top_notices(self, level: int = 1) -> list[Notice]:
        return [n for n in self.notices if n.level <= level]
