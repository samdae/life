"""Assembly: load every domain, then make the web app. The one place that names them all.

A domain's routes.py is its front door: its router, and what it registers with life.core.registry (its
app, workers, start-up steps, sections of 설정) and life.core.actions. Loading order is the order of
the layers, bottom first.
"""

from __future__ import annotations

import importlib
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from life.core import registry
from life.core.db.conn import init_all
from life.core.web import server

log = logging.getLogger("life.web")

DOMAINS = (
    "life.core.web.routes",
    "life.tools.ui.routes",
    "life.tools.appkit.routes",
    "life.apps.benefits.routes",
    "life.apps.stocks.routes",
    "life.assistant.family.routes",
    "life.assistant.profile.routes",
    "life.assistant.briefing.routes",
    "life.assistant.suggest.routes",
    "life.assistant.chat.routes",
    "life.assistant.settings.routes",
    "life.assistant.browse.routes",
)


def load() -> list:
    """Import every domain's front door (registering what it offers). Safe to call again."""
    return [importlib.import_module(name) for name in DOMAINS]


@asynccontextmanager
async def _lifespan(app: FastAPI):
    init_all()
    registry.run_startup()
    if os.environ.get("LIFE_DISABLE_WORKER") != "1":
        registry.start_workers()
    yield


def create_app() -> FastAPI:
    modules = load()
    server.check_unique()
    app = FastAPI(title="life", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    server.install(app)
    for module in modules:
        app.include_router(module.router)
    return app
