"""The driver of one turn of Claude Code in the app-making container (life-dev). docs/impl/42-assistant-builder.md

    docker run --rm -i ... life-dev:<hash> python /opt/dev/drive.py      the request on stdin

The request: {prompt, mode: "plan" | "build", session (to resume, or null), model, append (added to
Claude Code's own system prompt), max_turns}. The working folder is /work/app (the app's draft).

Every line of stdout is one JSON event:
    {"type": "session", "id"}                 the session (first thing once known)
    {"type": "progress", "kind", "text"}      what it is doing now: kind is read|write|run|web|think
    {"type": "say", "text"}                   something it said (the last one is the turn's reply)
    {"type": "ask", "questions": [...]}       it asked the member (AskUserQuestion): the turn ends here
    {"type": "plan", "text"}                  it finished planning (ExitPlanMode): the turn ends here
    {"type": "end", "session", "cost", "turns", "error"}   the last line, always

AskUserQuestion and ExitPlanMode are the two tools caught: they end the turn, life shows them in the
chat, and the member's answer is the next turn, which resumes this session. Every other tool is
allowed: the container is the box."""

from __future__ import annotations

import asyncio
import json
import sys

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, PermissionResultAllow,
                              PermissionResultDeny, ResultMessage, SystemMessage, TextBlock, ToolUseBlock)

CAUGHT_ASK = "질문은 life가 사용자에게 보여 줬어요. 답은 다음 메시지로 와요. 지금은 아무것도 하지 말고 멈추세요."
CAUGHT_PLAN = "계획은 사용자에게 보여 줬어요. 승인이나 고칠 점은 다음 메시지로 와요. 지금은 아무것도 하지 말고 멈추세요."


def emit(**event) -> None:
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def describe(name: str, data: dict) -> tuple[str, str]:
    """(kind, a few words) for a tool call, for the member who waits."""
    path = str(data.get("file_path") or data.get("path") or data.get("notebook_path") or "")
    short = path.rsplit("/", 1)[-1]
    if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return "write", f"{short} 쓰는 중"
    if name in ("Read", "Glob", "Grep", "LS"):
        return "read", f"{short or data.get('pattern') or ''} 살펴보는 중".strip()
    if name == "Bash":
        return "run", f"실행: {str(data.get('description') or data.get('command') or '')[:80]}"
    if name in ("WebFetch", "WebSearch"):
        return "web", f"웹: {str(data.get('url') or data.get('query') or '')[:80]}"
    if name in ("TodoWrite", "Task", "Agent"):
        return "think", "할 일을 정리하는 중"
    return "think", name


async def main() -> int:
    req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    caught: dict = {}

    async def can_use_tool(name, data, context):
        if name == "AskUserQuestion":
            caught.setdefault("ask", data.get("questions") or [])
            return PermissionResultDeny(message=CAUGHT_ASK, interrupt=True)
        if name == "ExitPlanMode":
            caught.setdefault("plan", data.get("plan") or "")
            return PermissionResultDeny(message=CAUGHT_PLAN, interrupt=True)
        return PermissionResultAllow(updated_input=data)

    options = ClaudeAgentOptions(
        system_prompt={"type": "preset", "preset": "claude_code", "append": req.get("append") or ""},
        setting_sources=["user", "project"],
        cwd="/work/app",
        permission_mode="plan" if req.get("mode") == "plan" else "default",
        can_use_tool=can_use_tool,
        resume=req.get("session") or None,
        model=req.get("model") or None,
        max_turns=int(req.get("max_turns") or 200),
    )
    session = req.get("session")
    end: dict = {"type": "end", "session": session, "cost": None, "turns": None, "error": None}
    try:
        async with ClaudeSDKClient(options=options) as client:
            await client.query(req["prompt"])
            async for message in client.receive_response():
                if isinstance(message, SystemMessage) and message.subtype == "init":
                    session = (message.data or {}).get("session_id") or session
                    emit(type="session", id=session, skills=(message.data or {}).get("skills"))
                elif isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, TextBlock) and block.text.strip():
                            emit(type="say", text=block.text.strip())
                        elif isinstance(block, ToolUseBlock) and block.name not in ("AskUserQuestion", "ExitPlanMode"):
                            kind, text = describe(block.name, block.input or {})
                            emit(type="progress", kind=kind, text=text)
                elif isinstance(message, ResultMessage):
                    session = message.session_id or session
                    end.update(session=session, cost=message.total_cost_usd, turns=message.num_turns)
                    if message.is_error and not caught:
                        end["error"] = str(message.result or "Claude Code가 오류로 끝났어요.")[:1000]
    except Exception as exc:  # noqa: BLE001 - whatever happens, the last line says so
        end["error"] = f"{exc.__class__.__name__}: {exc}"[:1000]
    if "ask" in caught:
        emit(type="ask", questions=caught["ask"])
    elif "plan" in caught:
        emit(type="plan", text=caught["plan"])
    end["session"] = session
    emit(**end)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
