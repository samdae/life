"""Codex CLI provider. See docs/impl/11-core-llm.md section 2."""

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
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import jsonschema
from jsonschema import validators

from life.core.config import home, settings, work_dir
from life.core.llm import cancel, models, usage
from life.core.llm.provider import (
    LLMError,
    LLMOutputError,
    LLMQuotaError,
    LLMResult,
    Tier,
    inline_files,
)

try:  # Windows only
    import msvcrt
except ImportError:  # pragma: no cover
    msvcrt = None  # type: ignore[assignment]

log = logging.getLogger("life.llm.codex")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
# How a model CLI is started: no console window on Windows; elsewhere in a process group of its own,
# so that _kill_tree can end it with everything it started.
SPAWN: dict = {"creationflags": _NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
_QUOTA_RE = re.compile(r"(?i)usage limit|rate limit|quota|too many requests|\b429\b")
_APPX_COMMAND = "(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation"
_NOT_FOUND_MESSAGE = (
    "Codex 앱 또는 CLI가 필요합니다. Codex를 설치하고 로그인한 뒤 다시 실행하세요. "
    "설치 위치를 찾지 못하면 life.toml에 codex_exe를 지정할 수 있습니다."
)

_exe_cache: Path | None = None
_cleaned = False


# --- executable lookup -----------------------------------------------------------------------


def _appx_codex() -> Path | None:
    for shell in ("powershell.exe", "pwsh"):
        try:
            proc = subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command", _APPX_COMMAND],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=_NO_WINDOW,
            )
        except FileNotFoundError:
            continue  # this shell is missing, try the next one
        except (subprocess.TimeoutExpired, OSError):
            return None
        location = (proc.stdout or "").strip().splitlines()
        if not location or not location[0].strip():
            return None
        candidate = Path(location[0].strip()) / "app" / "resources" / "codex.exe"
        return candidate if candidate.exists() else None
    return None


def find_codex_exe() -> Path:
    """Resolve the Codex executable and cache it in memory."""
    global _exe_cache
    if _exe_cache is not None and _exe_cache.exists():
        return _exe_cache
    _exe_cache = None
    configured = settings().codex_exe
    found: Path | None = None
    if configured and Path(configured).exists():
        found = Path(configured)
    if found is None:
        which = shutil.which("codex")
        if which:
            found = Path(which)
    if found is None:
        found = _appx_codex()
    if found is None:
        raise LLMError(_NOT_FOUND_MESSAGE)
    _exe_cache = found
    return found


# --- cross-process lock ----------------------------------------------------------------------


def _try_lock(fh) -> None:
    """Take the exclusive lock without blocking. Raises OSError when someone else holds it."""
    fh.seek(0)
    if msvcrt is not None:
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:  # pragma: no cover
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fh) -> None:
    fh.seek(0)
    if msvcrt is not None:
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:  # pragma: no cover
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def _exclusive_lock(timeout: float) -> Iterator[None]:
    root = home()
    root.mkdir(parents=True, exist_ok=True)
    fh = open(root / "llm.lock", "a+b")
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _try_lock(fh)
                break
            except OSError:
                cancel.check()  # stopped while waiting for the other call
                if time.monotonic() >= deadline:
                    raise LLMError(
                        f"다른 LLM 작업이 끝나기를 {int(timeout)}초 기다렸지만 끝나지 않았습니다."
                    ) from None
                time.sleep(1)
        try:
            yield
        finally:
            try:
                _unlock(fh)
            except OSError:
                pass
    finally:
        fh.close()


# --- helpers ---------------------------------------------------------------------------------


def parse_events(stdout: str) -> list[dict]:
    """JSON objects from stdout lines; lines that are not JSON objects are ignored."""
    events = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return events


def error_messages(events: list[dict]) -> list[str]:
    out: list[str] = []
    for ev in events:
        kind = ev.get("type")
        if kind == "error":
            msg = ev.get("message")
        elif kind == "turn.failed":
            err = ev.get("error")
            msg = err.get("message") if isinstance(err, dict) else None
        elif kind == "item.completed":
            item = ev.get("item")
            msg = item.get("message") if isinstance(item, dict) and item.get("type") == "error" else None
        else:
            continue
        if isinstance(msg, str) and msg:
            out.append(msg)
    return out


def final_message(events: list[dict]) -> str | None:
    """Text of the last agent message. With --output-schema it is the JSON answer.

    The answer is read from stdout rather than with `-o <file>`: the Codex app from the Microsoft
    Store refuses to write a file under %LOCALAPPDATA%\\Life ("path contains a reparse point").
    """
    text: str | None = None
    for ev in events:
        item = ev.get("item")
        if ev.get("type") == "item.completed" and isinstance(item, dict) \
                and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
            text = item["text"]
    return text


def sum_tokens(events: list[dict]) -> int | None:
    found = usage_of(events)
    return None if found is None else found["input"] + found["output"]


def usage_of(events: list[dict]) -> dict | None:
    """Token counts summed over the turn.completed events, None when there is none."""
    total: dict | None = None
    names = {"input": "input_tokens", "cached": "cached_input_tokens", "output": "output_tokens",
             "reasoning": "reasoning_output_tokens"}
    for ev in events:
        if ev.get("type") != "turn.completed" or not isinstance(ev.get("usage"), dict):
            continue
        total = total or {k: 0 for k in names}
        for key, name in names.items():
            value = ev["usage"].get(name)
            if isinstance(value, int):
                total[key] += value
    return total


# --- lean mode -------------------------------------------------------------------------------
# Codex sends its own agent instructions (about 28,000 characters), tool definitions and
# workspace notes before every prompt: about 13,000 tokens a call. This app only asks for one
# JSON answer about text that is inside the prompt, so all of that is turned off. Checked with
# `codex debug prompt-input` (codex-cli 0.171): about 2,700 characters are left.

LEAN_INSTRUCTIONS = (
    "Answer the user's request with one JSON object that follows the given output schema. "
    "Everything you need is in the request. Do not run commands, read files or use tools.\n"
)
LEAN_FEATURES_OFF = (
    "apps", "plugins", "skill_search", "tool_suggest", "multi_agent", "image_generation",
    "browser_use", "browser_use_external", "computer_use", "in_app_browser", "goals", "hooks",
    "remote_plugin", "shell_tool", "unified_exec", "view_image", "sleep_tool", "code_mode_host",
    "code_mode_host_grpc", "incremental_tools", "send_message_to_user_async",
)
LEAN_CONFIG = (
    "include_permissions_instructions=false",
    "include_environment_context=false",
    "skills.include_instructions=false",
    "include_collaboration_mode_instructions=false",
    "features.multi_agent=false",
)

_lean_failed = False  # set when a lean run failed to start; later runs in this process use plain mode


def _instructions_file() -> Path:
    path = work_dir() / "codex-instructions.md"
    if not path.is_file() or path.read_text(encoding="utf-8") != LEAN_INSTRUCTIONS:
        path.write_text(LEAN_INSTRUCTIONS, encoding="utf-8")
    return path


def lean_args() -> list[str]:
    toml_path = str(_instructions_file()).replace("\\", "/")
    args = ["-c", f'model_instructions_file="{toml_path}"']
    for item in LEAN_CONFIG:
        args += ["-c", item]
    for name in LEAN_FEATURES_OFF:
        args += ["--disable", name]
    return args


def _kill_tree(proc: subprocess.Popen) -> None:
    """End the process and everything it started (Codex and the Antigravity CLI start helpers)."""
    if sys.platform != "win32":
        import signal

        try:
            os.killpg(proc.pid, signal.SIGKILL)  # its own group: SPAWN's start_new_session
        except (ProcessLookupError, PermissionError, OSError):
            pass
    else:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=30,
                creationflags=_NO_WINDOW,
            )
        except Exception:  # noqa: BLE001 - best effort, proc.kill() follows
            log.warning("taskkill failed for pid %s", proc.pid)
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


def cleanup_workdirs(max_age_days: int = 3) -> int:
    """Remove working directories older than max_age_days. Returns how many were removed."""
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    for child in work_dir().iterdir():
        try:
            if child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed


def _validate(schema: dict, data: object) -> str | None:
    validator = validators.validator_for(schema)(schema)
    error = jsonschema.exceptions.best_match(validator.iter_errors(data))
    if error is None:
        return None
    path = "/".join(str(p) for p in error.absolute_path) or "(root)"
    return f"schema violation at {path} ({error.validator})"  # no message: it may quote model text


# --- provider --------------------------------------------------------------------------------


class CodexCliProvider:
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
        global _cleaned, _lean_failed
        cfg = settings()
        tier = models.normalize_tier(tier)
        model, effort = models.model_for("codex", tier)
        exe = find_codex_exe()

        if not _cleaned:
            _cleaned = True
            try:
                cleanup_workdirs()
            except OSError:
                log.warning("cleanup of old work folders failed")

        full_prompt = inline_files(prompt, files)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        safe_task = re.sub(r"[^A-Za-z0-9_.-]", "_", task) or "task"
        workdir = work_dir() / f"{safe_task}-{stamp}-{secrets.token_hex(3)}"
        workdir.mkdir(parents=True, exist_ok=True)
        schema_path = workdir / "schema.json"
        out_path = workdir / "out.json"
        log_path = workdir / "run.log"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        (workdir / "prompt.md").write_text(full_prompt, encoding="utf-8")
        log_path.write_text("", encoding="utf-8")

        # `--image` takes several values, so each comes before an option and never before the
        # final "-" (the prompt from stdin), which it would take for a file name.
        pictures = [a for p in images or [] for a in ("-i", str(Path(p).resolve()))]
        head = [
            str(exe), "exec", "--json", "--ignore-user-config", "--ignore-rules", "--ephemeral", "--skip-git-repo-check",
            *pictures,
            "-s", "read-only",
            "-m", model,
            "-c", f"model_reasoning_effort={effort}",
            "-c", "web_search=disabled",
        ]  # fmt: skip
        tail = [
            "-C", str(workdir),
            "--output-schema", str(schema_path),
            "--color", "never",
            "-",
        ]  # fmt: skip
        lean = bool(cfg.codex_lean) and not _lean_failed
        env = dict(os.environ)
        env["NO_COLOR"] = "1"
        stdin_bytes = full_prompt.encode("utf-8")

        cancel.check()
        with _exclusive_lock(timeout):
            started = time.monotonic()
            reason = "no attempt was made"
            last_exit = 0
            last_messages: list[str] = []
            for attempt in (1, 2):
                if out_path.exists():
                    out_path.unlink()
                args = head + (lean_args() if lean else []) + tail
                attempt_started = time.monotonic()
                try:
                    proc = subprocess.Popen(
                        args,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env=env,
                        **SPAWN,
                    )
                except OSError as exc:
                    raise LLMError(f"Codex를 실행하지 못했습니다: {exc}") from exc
                try:
                    with cancel.on_cancel(lambda: _kill_tree(proc)):
                        out_b, err_b = proc.communicate(input=stdin_bytes, timeout=timeout)
                except subprocess.TimeoutExpired:
                    _kill_tree(proc)
                    try:
                        proc.communicate(timeout=10)
                    except Exception:  # noqa: BLE001
                        pass
                    with open(log_path, "a", encoding="utf-8") as fh:
                        fh.write(f"=== attempt {attempt}: timeout after {timeout}s ===\n")
                    raise LLMError(
                        f"Codex가 {timeout}초 안에 끝나지 않아 중단했습니다. 자세한 내용은 {log_path} 를 확인하세요."
                    ) from None
                if cancel.current() is not None and cancel.current().is_set():
                    with open(log_path, "a", encoding="utf-8") as fh:
                        fh.write(f"=== attempt {attempt}: stopped by the member ===\n")
                    cancel.check()
                stdout = (out_b or b"").decode("utf-8", errors="replace")
                stderr = (err_b or b"").decode("utf-8", errors="replace")
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(f"=== attempt {attempt}: exit code {proc.returncode}{' (lean)' if lean else ''} ===\n")
                    fh.write("--- stdout ---\n" + stdout + "\n--- stderr ---\n" + stderr + "\n")
                events = parse_events(stdout)
                messages = error_messages(events)
                spent = usage_of(events)
                answer = final_message(events)
                if answer is not None:
                    out_path.write_text(answer, encoding="utf-8")  # kept for reading the run later

                data: dict | None = None
                if proc.returncode != 0:
                    reason = f"Codex 종료 코드 {proc.returncode}"
                elif answer is None:
                    reason = "Codex가 답을 내지 않았습니다"
                else:
                    try:
                        parsed = json.loads(answer.lstrip("﻿"))
                    except ValueError:
                        reason = "답이 올바른 JSON이 아닙니다"
                    else:
                        problem = _validate(schema, parsed)
                        if problem is None and isinstance(parsed, dict):
                            data = parsed
                        else:
                            reason = "결과가 스키마와 맞지 않습니다" + (f" ({problem})" if problem else "")
                if spent is not None or data is not None:
                    usage.record(task=task, tier=tier, model=model, ok=data is not None, usage=spent,
                                 seconds=time.monotonic() - attempt_started)
                if data is not None:
                    return LLMResult(
                        data=data,
                        tier=tier,
                        model=model,
                        seconds=time.monotonic() - started,
                        tokens=sum_tokens(events),
                        workdir=workdir,
                    )
                if _QUOTA_RE.search("\n".join(messages) + "\n" + stderr):
                    raise LLMQuotaError("Codex 사용 한도에 도달했습니다. 한도가 풀린 뒤 다시 실행하세요.")
                last_exit = proc.returncode
                last_messages = messages
                log.warning("codex %s attempt %d failed: %s", task, attempt, reason)
                if lean and proc.returncode != 0 and spent is None:
                    # Codex stopped before the model answered: an option of lean mode may not
                    # exist in this Codex version. The second attempt runs in plain mode.
                    _lean_failed = True
                    lean = False
                    log.warning("codex lean mode failed to start; using plain mode from now on")

        if last_exit != 0:
            detail = " / ".join(last_messages)[:500]
            raise LLMError(f"Codex 실행에 실패했습니다 (종료 코드 {last_exit}). {detail}".strip())
        raise LLMOutputError(f"Codex 출력을 얻지 못했습니다: {reason}")
