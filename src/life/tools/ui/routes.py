"""UI 모음 (/settings/ui): every part of life-ui on one page.

docs/impl/20-tools-ui.md"""

from __future__ import annotations

from fastapi import APIRouter, Request

from life.core.web import server
from life.tools.appkit import spec as app_spec

router = APIRouter()


@router.get("/settings/ui")
def ui_gallery(request: Request):
    """UI 모음: every part of life-ui (life's pages and the app screens share it), in both themes."""
    return server.page(request, "ui", {"colors": list(app_spec.COLORS)}, title="UI 모음 · life", tab="settings")
