"""UI 모음 (/settings/ui): every part of life-ui on one page.

docs/impl/20-tools-ui.md"""

from __future__ import annotations

from fastapi import APIRouter, Request

from life.core.web.server import render
from life.tools.appkit import spec as app_spec

router = APIRouter()


@router.get("/settings/ui")
def ui_gallery(request: Request):
    """UI 모음: every part of life-ui (life's pages and the app screens share it), in both themes."""
    return render(request, "ui.html", tab="settings", colors=list(app_spec.COLORS))
