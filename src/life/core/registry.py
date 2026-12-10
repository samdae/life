"""The registry: how the assistant sees the apps without importing them.

Each domain registers what it offers when life.boot imports it. The assistant (and the shell) then
ask the registry, never the app's own modules:

    APP = registry.register(registry.App(key="benefits", name="정부 혜택", icon="🏛️", color="teal",
                                         url="/benefits", pages=[registry.Page("wallet", "/wallet", "내 혜택")]))
    APP.report = report.build                    # in routes.py, once its modules are there
    APP.answer_context = ask.context
    registry.add_worker(trend.start_worker)
    registry.on_startup(requeue_stale)
    registry.add_app_links(related_links)        # extra lines in a built app's menu

What an app offers (docs/impl/00-ground-rules.md "등록부"):
- report(ctx) -> core.report.Report or a list of them: the data the briefing, the home and the pushes draw.
- answer_context(ctx, question, subject) -> dict | None: what it knows for a question (물어보기):
  {"focus": the title of what the question is about (when the subject is its own) or None,
   "sources": [core.report.Source, ...]}. `subject` is what the question was asked about
  ({"item_id": n}) or None.
- subjects(ctx, ids) -> {id: {"title", "url"}}: the things a question can be about, for the ids it knows.
- frame(page, request, me) -> dict | None: its own frame around one of the assistant's pages (정부 혜택
  shows 물어보기 under its tabs): {"template": a template with a `page` block, ...what that template reads}.
- pages: the screens the chat can open for the member (Page).
- its actions are registered apart, in core.actions (the same functions for the screen and the chat).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger("life.registry")


@dataclass
class Page:
    """A screen of an app that the chat can open for the member (the reply's `open`)."""

    key: str          # the name the chat's model picks ("wallet")
    url: str
    label: str        # on the button ("내 혜택" 열기)
    hint: str = ""    # what the screen is, as the model reads it (the label when empty)


@dataclass
class App:
    """A built-in app. The apps a member made are not registered one by one: the app kit
    (life.tools.appkit) reports for all of them with one provider."""

    key: str
    name: str
    icon: str
    color: str
    url: str
    order: int = 100                                   # the default place among the home's icons
    report: Callable[[Any], Any] | None = None         # (ctx) -> Report | list[Report] | None
    answer_context: Callable[..., Any] | None = None   # (ctx, question, subject) -> dict | None
    subjects: Callable[..., dict] | None = None        # (ctx, ids) -> {id: {"title", "url"}}
    frame: Callable[..., Any] | None = None            # (page, request, me) -> dict | None
    pages: list[Page] = field(default_factory=list)    # the screens the chat can open


_apps: dict[str, App] = {}
_report_providers: list[Callable[[Any], Any]] = []
_workers: list[tuple[str, Callable[[], None]]] = []
_startup: list[Callable[[], None]] = []
_app_links: list[Callable[[Any, dict], list[dict]]] = []


def register(app: App) -> App:
    """Add a built-in app (again with the same key replaces it: a module imported twice)."""
    _apps[app.key] = app
    return app


def apps() -> list[App]:
    return sorted(_apps.values(), key=lambda a: (a.order, a.key))


def get(key: str) -> App | None:
    return _apps.get(key)


# --- reports -------------------------------------------------------------------------------------------


def add_report_provider(fn: Callable[[Any], Any]) -> None:
    """A provider that reports for many apps at once (the app kit: one Report per app a member made)."""
    if fn not in _report_providers:
        _report_providers.append(fn)


def reports(ctx) -> list:
    """Every Report for this member: the built-in apps in order, then the providers'. A provider that
    fails is logged and left out: one app's trouble must not empty the briefing."""
    out: list = []
    sources = [(a.key, a.report) for a in apps() if a.report is not None]
    sources += [(getattr(fn, "__module__", "?"), fn) for fn in _report_providers]
    for name, fn in sources:
        try:
            got = fn(ctx)
        except Exception:  # noqa: BLE001
            log.exception("report of %s failed", name)
            continue
        if got is None:
            continue
        out += list(got) if isinstance(got, (list, tuple)) else [got]
    return out


# --- 물어보기: what the apps know for a question ----------------------------------------------------


def answer_contexts(ctx, question: str, subject: dict | None = None) -> list[dict]:
    """What the apps know for a question: [{app, focus, sources}] from each app that has something.
    An app that fails here fails the answer: one given without its sources would mislead."""
    out = []
    for app in apps():
        if app.answer_context is None:
            continue
        got = app.answer_context(ctx, question, subject)
        if got:
            out.append({"app": app.key, **got})
    return out


def subjects(ctx, ids) -> dict:
    """{id: {"title", "url", "app"}} for the ids some app knows as a thing a question can be about."""
    ids = [i for i in dict.fromkeys(ids) if i is not None]
    out: dict = {}
    if not ids:
        return out
    for app in apps():
        if app.subjects is None:
            continue
        try:
            got = app.subjects(ctx, ids) or {}
        except Exception:  # noqa: BLE001
            log.exception("subjects of %s failed", app.key)
            continue
        for key, value in got.items():
            out.setdefault(key, {**value, "app": app.key})
    return out


def frame(page: str, request, me) -> dict | None:
    """The frame an app draws around one of the assistant's pages (the first app that hosts it):
    {"frame": {"name": the React frame (core/web/ui/frame.tsx), ...what it reads}, "shell": base.html's
    names}, or None when no app does."""
    for app in apps():
        if app.frame is None:
            continue
        try:
            got = app.frame(page, request, me)
        except Exception:  # noqa: BLE001
            log.exception("frame of %s failed", app.key)
            continue
        if got:
            return got
    return None


def pages() -> list[Page]:
    """The screens of the apps that the chat can open, in the apps' order. A key taken by an
    earlier app is left out."""
    out: dict[str, Page] = {}
    for app in apps():
        for page in app.pages:
            if page.key in out:
                log.warning("page %s of %s is taken by another app", page.key, app.key)
                continue
            out[page.key] = page
    return list(out.values())


# --- a built app's menu ----------------------------------------------------------------------------


def add_app_links(fn: Callable[[Any, dict], list[dict]]) -> None:
    """fn(ctx, app_row) -> [{label, url, count}]: lines another domain adds to a built app's menu
    and to its card in the briefing (정부 혜택: the benefits that relate to the app's words)."""
    if fn not in _app_links:
        _app_links.append(fn)


def app_links(ctx, app_row: dict) -> list[dict]:
    out: list[dict] = []
    for fn in _app_links:
        try:
            out += fn(ctx, app_row) or []
        except Exception:  # noqa: BLE001
            log.exception("app links of %s failed", getattr(fn, "__module__", "?"))
    return out


# --- the sections of 설정 ---------------------------------------------------------------------------


@dataclass
class SettingsSection:
    """One card of 설정, brought by the domain that owns what it shows."""

    key: str
    order: int                                   # where it stands on the page (10, 20, ...)
    template: str                                # the partial that draws it (found by name)
    context: Callable[[Any, Any], Any] | None = None   # (ctx, request) -> names for it; None hides it
    script: str | None = None                    # its JS file (found by name), a part of Life.page("settings")


_settings: dict[str, SettingsSection] = {}


def add_settings_section(key: str, order: int, template: str,
                         context: Callable[[Any, Any], Any] | None = None, script: str | None = None) -> None:
    _settings[key] = SettingsSection(key, order, template, context, script)


def settings_sections() -> list[SettingsSection]:
    return sorted(_settings.values(), key=lambda s: (s.order, s.key))


# --- workers and start-up --------------------------------------------------------------------------


def add_worker(start: Callable[[], None], name: str | None = None) -> None:
    """A background worker of a domain (a thread it starts itself); started once by the server."""
    label = name or f"{start.__module__}.{start.__name__}"
    if all(n != label for n, _ in _workers):
        _workers.append((label, start))


def start_workers() -> None:
    for name, start in _workers:
        try:
            start()
        except Exception as exc:  # noqa: BLE001 - the rest of life still works
            log.warning("worker %s did not start: %s", name, exc)


def on_startup(fn: Callable[[], None]) -> None:
    """Something to put right when the server starts (work a dead server left as 'running')."""
    if fn not in _startup:
        _startup.append(fn)


def run_startup() -> None:
    for fn in _startup:
        try:
            fn()
        except Exception:  # noqa: BLE001
            log.exception("start-up step %s failed", getattr(fn, "__name__", fn))
