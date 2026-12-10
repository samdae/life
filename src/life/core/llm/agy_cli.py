"""Gemini through the Antigravity CLI (agy), signed in with a Google account on the server PC.
See docs/impl/11-core-llm.md section 8.

One call = one `agy` process in headless mode: the prompt goes in on stdin as one stream-json user
event (a prompt as an argument would hit Windows' command-line length), stdin is closed, and the
`result` event at the end carries the schema-checked answer (`--json-schema`) and the usage.
`--mode default` makes every file write and command wait for an approval that headless mode cannot
give, so they are refused: the model only answers.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from life.core.config import settings, work_dir
from life.core.llm import cancel, models, usage
from life.core.llm.codex_cli import SPAWN, _kill_tree, _validate
from life.core.llm.provider import LLMError, LLMOutputError, LLMQuotaError, LLMResult, Tier, inline_files

log = logging.getLogger("life.llm.agy")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_QUOTA_RE = re.compile(r"(?i)usage limit|rate limit|quota|too many requests|\b429\b|out of credits|resource.?exhausted")
_LOGIN_RE = re.compile(r"(?i)sign.?in|log.?in|authenticat|not authorized|unauthori[sz]ed|credentials")
NOT_FOUND = ("Antigravity CLI(agy)가 필요해요. 서버 PC에 설치하고 한 번 실행해 구글 계정으로 로그인해 주세요. "
             "설치 위치를 못 찾으면 life.toml에 agy_exe를 적어 주세요.")
NOT_SIGNED_IN = "Antigravity CLI에 로그인되어 있지 않아요. 서버 PC에서 agy를 한 번 실행해 구글 계정으로 로그인해 주세요."
INSTRUCTIONS = ("아래 요청에 JSON 객체 하나로만 답하세요. 필요한 것은 모두 요청 안에 있습니다. "
                "파일을 읽거나 쓰지 말고, 명령을 실행하지 말고, 도구를 쓰지 마세요.\n\n")


def find_agy() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    for candidate in (settings().agy_exe, shutil.which("agy"),
                      Path(local) / "agy" / "bin" / "agy.exe" if local else None,
                      Path.home() / ".local" / "bin" / "agy"):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise LLMError(NOT_FOUND)


def installed() -> bool:
    try:
        find_agy()
        return True
    except LLMError:
        return False


def parse_events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def final_result(events: list[dict]) -> dict | None:
    """The last `result` event's payload (stream-json), or a whole json envelope."""
    for event in reversed(events):
        if event.get("event") == "result" and isinstance(event.get("result"), dict):
            return event["result"]
        if "status" in event and "response" in event:
            return event
    return None


def usage_of(result: dict | None) -> dict | None:
    u = (result or {}).get("usage")
    if not isinstance(u, dict):
        return None
    return {"input": int(u.get("input_tokens") or 0), "cached": int(u.get("cache_read_tokens") or 0),
            "output": int(u.get("output_tokens") or 0), "reasoning": int(u.get("thinking_tokens") or 0)}


def _answer(result: dict) -> object:
    if isinstance(result.get("structured_output"), (dict, list)):
        return result["structured_output"]
    text = str(result.get("response") or "").strip().lstrip("﻿")
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                return None
    return None


class AntigravityCliProvider:
    def run(
        self,
        task: str,
        prompt: str,
        *,
        schema: dict,
        tier: Tier = "normal",
        files: dict[str, str] | None = None,
        timeout: int = 900,
        images: list[Path] | None = None,
    ) -> LLMResult:
        if images:
            raise LLMError("Antigravity CLI로는 사진을 보낼 수 없어요.")
        tier = models.normalize_tier(tier)
        model, _ = models.model_for("gemini", tier)
        exe = find_agy()

        full_prompt = INSTRUCTIONS + inline_files(prompt, files)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        safe_task = re.sub(r"[^A-Za-z0-9_.-]", "_", task) or "task"
        workdir = work_dir() / f"{safe_task}-{stamp}-{secrets.token_hex(3)}"
        workdir.mkdir(parents=True, exist_ok=True)
        schema_path = workdir / "schema.json"
        log_path = workdir / "run.log"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        (workdir / "prompt.md").write_text(full_prompt, encoding="utf-8")
        log_path.write_text("", encoding="utf-8")

        args = [str(exe), "--input-format", "stream-json", "--output-format", "stream-json",
                "--mode", "default", "--model", model, "--json-schema", str(schema_path),
                "--print-timeout", f"{int(timeout)}s"]
        line = json.dumps({"event": "user", "message": {"content": full_prompt}}, ensure_ascii=False) + "\n"
        env = dict(os.environ)
        env["NO_COLOR"] = "1"

        started = time.monotonic()
        reason = "no attempt was made"
        last_error = ""
        run_failed = False
        for attempt in (1, 2):
            cancel.check()
            attempt_started = time.monotonic()
            try:
                proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        cwd=str(workdir), env=env, **SPAWN)
            except OSError as exc:
                raise LLMError(f"Antigravity CLI를 실행하지 못했어요: {exc}") from exc
            try:
                with cancel.on_cancel(lambda: _kill_tree(proc)):
                    out_b, err_b = proc.communicate(input=line.encode("utf-8"), timeout=timeout + 30)
            except subprocess.TimeoutExpired:
                _kill_tree(proc)
                try:
                    proc.communicate(timeout=10)
                except Exception:  # noqa: BLE001
                    pass
                raise LLMError(f"Gemini가 {timeout}초 안에 끝나지 않아 멈췄어요.") from None
            cancel.check()
            stdout = (out_b or b"").decode("utf-8", errors="replace")
            stderr = (err_b or b"").decode("utf-8", errors="replace")
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(f"=== attempt {attempt}: exit code {proc.returncode} ===\n--- stdout ---\n{stdout}\n"
                         f"--- stderr ---\n{stderr}\n")
            result = final_result(parse_events(stdout))
            spent = usage_of(result)
            status = str((result or {}).get("status") or "")
            error = str((result or {}).get("error") or "")
            data: dict | None = None
            if result is None:
                reason = f"Gemini가 결과를 내지 않았어요 (종료 코드 {proc.returncode})"
            elif status != "SUCCESS":
                reason = f"Gemini 실행 상태 {status or '알 수 없음'}"
            else:
                parsed = _answer(result)
                problem = _validate(schema, parsed) if parsed is not None else "답이 JSON이 아니에요"
                if problem is None and isinstance(parsed, dict):
                    data = parsed
                else:
                    reason = "결과가 스키마와 맞지 않아요" + (f" ({problem})" if problem else "")
            if spent is not None and (spent["input"] or spent["output"]):
                usage.record(task=task, tier=tier, model=model, ok=data is not None, usage=spent,
                             seconds=time.monotonic() - attempt_started)
            if data is not None:
                return LLMResult(data=data, tier=tier, model=model, seconds=time.monotonic() - started,
                                 tokens=spent["input"] + spent["output"] if spent else None, workdir=workdir)
            said = f"{error}\n{stderr}"
            if _QUOTA_RE.search(said):
                raise LLMQuotaError("Gemini 사용 한도에 도달했어요. 한도가 풀린 뒤 다시 쓸 수 있어요.")
            if result is None or status in ("ERROR", "INVALID", "WAITING"):
                if _LOGIN_RE.search(said):
                    raise LLMError(NOT_SIGNED_IN)
                if "not recognized as a known model" in error:
                    raise LLMError(f"Gemini 모델 이름 '{model}'을 Antigravity CLI가 모른대요. 설정 > AI 모델에서 다시 골라 주세요.")
            last_error = error[:300]
            run_failed = result is None or status != "SUCCESS"
            log.warning("agy %s attempt %d failed: %s", task, attempt, reason)
        if run_failed:
            raise LLMError(f"Gemini 실행에 실패했어요. {reason}. {last_error}".strip())
        raise LLMOutputError(f"Gemini 출력을 얻지 못했어요: {reason}")


def list_models(timeout: int = 60) -> list[str]:
    """`agy models`: the slugs this account may use ([] when agy is missing or the list fails)."""
    try:
        exe = find_agy()
        proc = subprocess.run([str(exe), "models"], capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    except (LLMError, OSError, subprocess.TimeoutExpired):
        return []
    text = (proc.stdout or b"").decode("utf-8", errors="replace")
    return [m.group(1) for m in re.finditer(r"^\s*(gemini-[A-Za-z0-9._-]+)\s", text, re.M)]
