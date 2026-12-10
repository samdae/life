"""The browse loop: a model reads the page and picks one step at a time, until it is done, it stops, it
reaches a step only the member may take, or the steps run out. docs/impl/47-assistant-browse.md

The model sees text only (the page's words and its numbered elements), so any provider can drive it:
the call goes through the router at the 고성능 grade. Code keeps the rules a page cannot talk it out
of: the browser opens internet pages only and never fills a password, card or ID field
(tools/toolkit/browser.py), and a click on what looks like paying, ordering, sending, submitting or
deleting ends the task and hands it to the member, whatever the model said.
"""

from __future__ import annotations

import logging
import re
from typing import Callable

from life.core import config
from life.core.llm.provider import LLMError, LLMOutputError, LLMProvider, get_provider, load_schema, render_prompt
from life.tools.toolkit.browser import Browser, BrowserError, items_text

log = logging.getLogger("life.browse")

MAX_STEPS = 20          # steps a task may take
HISTORY_STEPS = 12      # earlier steps the prompt shows
STEP_TIMEOUT = 300      # seconds for one model call
MAX_BAD_ANSWERS = 3     # model answers in a row that could not be used
GOAL_CHARS = 500

# Words on a button that mean a step the member must take themselves.
RISKY = re.compile(r"결제|구매|주문|송금|이체|탈퇴|삭제|제출|전송|보내기|신청하기|예약하기|예약\s*확정|가입하기|등록하기|"
                   r"동의하고|확인\s*후\s*결제|\b(pay|buy|purchase|checkout|check out|place order|order now|submit|"
                   r"send|delete|remove|sign up|subscribe)\b", re.I)

P_START = "브라우저를 여는 중이에요"
HANDOFF = "여기서부터는 되돌릴 수 없는 단계라 직접 해 주셔야 해요."
LIMIT = "단계가 너무 많아져서 멈췄어요."


class Stopped(Exception):
    """The member stopped the task, or deleted it, while it ran."""


def risky(item: dict | None) -> bool:
    """A button (or a short link) whose words mean paying, ordering, sending, submitting or deleting."""
    if not item:
        return False
    button = item.get("tag") == "button" or item.get("role") == "button" or \
        item.get("type") in ("submit", "button", "image")
    short_link = item.get("tag") == "a" and len(item.get("name") or "") <= 15
    return bool((button or short_link) and RISKY.search(item.get("name") or ""))


def _line(step: dict) -> str:
    what = step["action"]
    if step.get("ref"):
        what += f" [{step['ref']}]"
        if step.get("target"):
            what += f" \"{step['target']}\""
    if step.get("text"):
        what += f" '{step['text']}'"
    if step.get("url"):
        what += f" {step['url']}"
    line = f"{step['n']}. {what} — {step.get('thought') or ''}".rstrip(" —")
    return line + (f"\n   → 실패: {step['error']}" if step.get("error") else "")


def history_text(steps: list[dict]) -> str:
    if not steps:
        return "(아직 없음. 첫 단계다)"
    shown = steps[-HISTORY_STEPS:]
    head = f"(앞의 {len(steps) - len(shown)}단계는 생략)\n" if len(steps) > len(shown) else ""
    return head + "\n".join(_line(s) for s in shown)


def _prompt(task: dict, member: str, snap: dict, steps: list[dict], n: int) -> str:
    blank = not snap.get("url") or snap["url"].startswith("about:")
    goal = task["goal"] + (f"\n(시작 주소: {task['start_url']})" if task.get("start_url") else "")
    return render_prompt(
        "browse", member=member, today=config.today_local().isoformat(), goal=goal,
        history=history_text(steps), step=str(n), max_steps=str(MAX_STEPS),
        url="(아직 연 페이지 없음. open으로 시작한다)" if blank else snap["url"],
        title="" if blank else (snap.get("title") or ""),
        items="(없음)" if blank else items_text(snap.get("items") or []),
        text="(없음)" if blank else (snap.get("text") or "(글 없음)"))


def _act(browser: Browser, data: dict) -> None:
    action, ref = data["action"], int(data.get("ref") or 0)
    if action == "open":
        browser.open(data.get("url") or "")
    elif action == "click":
        browser.click(ref)
    elif action == "fill":
        browser.fill(ref, data.get("text") or "")
    elif action == "select":
        browser.select(ref, data.get("text") or "")
    elif action == "press":
        browser.press((data.get("text") or "Enter").strip())
    elif action in ("scroll_down", "scroll_up"):
        browser.scroll(down=action == "scroll_down")
    elif action == "back":
        browser.back()
    else:
        raise BrowserError(f"모르는 동작이에요: {action}")


def run_task(task: dict, *, provider: LLMProvider | None = None, member: str = "가족",
             browser: Browser | None = None,
             on_step: Callable[[list[dict], str], None] = lambda steps, progress: None,
             check: Callable[[], None] = lambda: None) -> tuple[list[dict], dict]:
    """Does one task. on_step(steps, progress) after every step; check() raises Stopped when the member
    stopped it. Returns (steps, result); result is {kind, answer, url, title}: kind 'done' (the model
    says it found it or finished), 'stop' (it could not go on), 'handoff' (the next step is the
    member's), 'limit' (the steps ran out). BrowserError when the browser cannot start; LLMError when
    no model answers."""
    provider = provider or get_provider()
    schema = load_schema("browse")
    steps: list[dict] = []
    bad = 0
    own = browser is None
    browser = browser or Browser()
    try:
        on_step(steps, P_START)
        browser.start()
        if task.get("start_url"):
            try:
                browser.open(task["start_url"])
            except BrowserError as exc:
                steps.append({"n": 0, "action": "open", "url": task["start_url"], "error": str(exc)})
        snap = {"url": browser.url, "title": "", "text": "", "items": []}
        for n in range(1, MAX_STEPS + 1):
            check()
            if browser.url and not browser.url.startswith("about:"):
                try:
                    snap = browser.snapshot()
                except BrowserError as exc:
                    snap = {"url": browser.url, "title": "", "text": f"(페이지를 읽지 못함: {exc})", "items": []}
            try:
                data = provider.run("browse", _prompt(task, member, snap, steps, n), schema=schema, tier="high",
                                    timeout=STEP_TIMEOUT).data
            except LLMOutputError as exc:
                bad += 1
                log.info("browse: task %s step %s: unusable answer: %s", task.get("id"), n, exc)
                if bad >= MAX_BAD_ANSWERS:
                    raise LLMError("AI 모델의 답을 여러 번 쓸 수 없었어요.") from exc
                continue
            bad = 0
            check()
            item = browser.item(data.get("ref") or 0) if data["action"] in ("click", "fill", "select") else None
            step = {"n": n, "action": data["action"], "thought": data.get("thought", "")[:300],
                    "ref": int(data.get("ref") or 0) if data["action"] in ("click", "fill", "select") else 0,
                    "target": (item or {}).get("name", ""), "text": (data.get("text") or "")[:200],
                    "url": (data.get("url") or "")[:300] if data["action"] == "open" else "", "at": snap.get("url", "")}
            if data["action"] in ("done", "stop"):
                steps.append(step)
                on_step(steps, "정리하는 중이에요")
                return steps, {"kind": data["action"], "answer": (data.get("answer") or "").strip()[:4000],
                               "url": browser.url, "title": snap.get("title", "")}
            if data.get("irreversible") or (data["action"] == "click" and risky(item)):
                step["handoff"] = True
                steps.append(step)
                said = (data.get("answer") or "").strip()
                where = f"‘{item.get('name')}’ 버튼" if item and item.get("name") else "다음 단계"
                answer = f"{where} 앞에서 멈췄어요. {HANDOFF}" + (f"\n{said}" if said else "")
                return steps, {"kind": "handoff", "answer": answer[:4000], "url": browser.url,
                               "title": snap.get("title", "")}
            try:
                _act(browser, data)
            except BrowserError as exc:
                step["error"] = str(exc)
            steps.append(step)
            on_step(steps, f"{n}단계: {_line(step).split(' — ')[0].split('. ', 1)[-1][:80]}")
        return steps, {"kind": "limit", "answer": LIMIT, "url": browser.url, "title": snap.get("title", "")}
    finally:
        if own:
            browser.close()
