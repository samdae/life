"""브라우저 일: the pages of the tasks the assistant does in a browser, and their API.

docs/impl/47-assistant-browse.md"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from life.assistant.browse import actions as browse_actions  # registers browse.start, browse.stop, browse.delete
from life.assistant.browse import agent, repo, worker
from life.core import actions, registry
from life.core.context import Ctx
from life.core.web.server import as_dict, error_page, family_db, me_db, member_of, page
from life.tools.toolkit import browser

router = APIRouter()

KIND_LABELS = {"done": "끝남", "stop": "못 끝냄", "handoff": "직접 하실 단계", "limit": "너무 길어 멈춤"}


@router.get("/browse")
def browse_page(request: Request, family=Depends(family_db)):
    """The box for a new task and the member's earlier ones."""
    return page(request, "browse", {"tasks": repo.list_for(family, member_of(request)["id"]),
                                    "installed": browser.installed(), "kinds": KIND_LABELS},
                title="브라우저 일 · life", tab="apps")


@router.get("/browse/{task_id}")
def browse_task_page(task_id: int, request: Request, family=Depends(family_db)):
    row = repo.get(family, task_id)
    if row is None or row["member_id"] != member_of(request)["id"]:
        return error_page(request, 404, browse_actions.NOT_FOUND)
    return page(request, "browse_task", {"t": row, "kinds": KIND_LABELS, "max_steps": agent.MAX_STEPS},
                title="브라우저 일 · life", tab="apps")


@router.post("/api/browse")
def browse_new(request: Request, payload: Any = Body(default=None), me=Depends(me_db)):
    """A new task: the action browse.start (actions.py)."""
    data = as_dict(payload) or {}
    args = {"goal": data["goal"] if isinstance(data.get("goal"), str) else ""}
    if isinstance(data.get("url"), str) and data["url"].strip():
        args["url"] = data["url"]
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "browse.start", args)


@router.post("/api/browse/{task_id}/stop")
def browse_stop(task_id: int, request: Request, me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "browse.stop", {"task_id": task_id})


@router.post("/api/browse/{task_id}/delete")
def browse_delete(task_id: int, request: Request, me=Depends(me_db)):
    with Ctx.of(request, me) as ctx:
        return actions.run(ctx, "browse.delete", {"task_id": task_id})


registry.add_worker(worker.start_worker)
