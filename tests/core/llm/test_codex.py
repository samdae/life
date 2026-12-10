from __future__ import annotations

import json
import os
import subprocess
import threading
import time

import pytest

from life.core.llm import codex_cli
from life.core.llm.codex_cli import CodexCliProvider, cleanup_workdirs
from life.core.llm.provider import LLMError, LLMOutputError, LLMQuotaError

SCHEMA = {
    "type": "object",
    "properties": {"n": {"type": "integer"}},
    "required": ["n"],
    "additionalProperties": False,
}
GOOD = json.dumps({"n": 7})


def ev(*events):
    return "\n".join(json.dumps(e) for e in events) + "\n"


def good_events(inp=21665, out=803):
    return ev(
        {"type": "thread.started", "thread_id": "t"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": GOOD}},
        {"type": "turn.completed", "usage": {"input_tokens": inp, "cached_input_tokens": 0, "output_tokens": out}},
    )


def error_events(message):
    return ev(
        {"type": "thread.started", "thread_id": "t"},
        {"type": "item.completed", "item": {"id": "item_0", "type": "error", "message": message}},
        {"type": "turn.started"},
        {"type": "error", "message": message},
        {"type": "turn.failed", "error": {"message": message}},
    )


class Script:
    """Replaces subprocess.Popen / subprocess.run inside codex_cli. Never starts a process."""

    def __init__(self):
        # each: (returncode, stdout, stderr, answer_text | None) or "timeout". A non-None answer is
        # added to stdout as the last agent_message event, as real Codex does.
        self.steps: list = []
        self.launches: list[dict] = []
        self.runs: list[list[str]] = []
        self.killed: list[int] = []
        self.unblock = threading.Event()

    def popen(self, args, **kw):
        script = self

        class FakeProc:
            pid = 4242
            returncode = 0

            def __init__(self):
                self.timed_out = False

            def communicate(self, input=None, timeout=None):
                if self.timed_out:
                    return b"", b""
                step = script.steps.pop(0) if len(script.steps) > 1 else script.steps[0]
                launch = {"args": list(args), "kw": kw, "stdin": input, "timeout": timeout}
                script.launches.append(launch)
                if step == "timeout":
                    self.timed_out = True
                    raise subprocess.TimeoutExpired(args, timeout)
                if step == "block":  # runs until killed
                    script.unblock.wait(5)
                    self.returncode = 1
                    return b"", b""
                rc, out, err, answer = step
                self.returncode = rc
                if answer is not None:
                    out += ("\n" if out and not out.endswith("\n") else "") + ev({"type": "item.completed",
                               "item": {"id": "item_9", "type": "agent_message", "text": answer}})
                return out.encode("utf-8"), err.encode("utf-8")

            def kill(self):
                script.killed.append(self.pid)
                script.unblock.set()

        return FakeProc()

    def run(self, args, **kw):
        self.runs.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("LIFE_"):
            monkeypatch.delenv(name)
    home = tmp_path / "home"
    monkeypatch.setenv("LIFE_HOME", str(home))
    exe = tmp_path / "codex.exe"
    exe.write_text("fake", encoding="utf-8")
    monkeypatch.setattr(codex_cli, "_exe_cache", None)
    monkeypatch.setattr(codex_cli, "_cleaned", True)
    monkeypatch.setattr(codex_cli, "_lean_failed", False)
    monkeypatch.setattr(codex_cli.shutil, "which", lambda name: str(exe))
    script = Script()
    monkeypatch.setattr(codex_cli.subprocess, "Popen", script.popen)
    monkeypatch.setattr(codex_cli.subprocess, "run", script.run)
    script.home = home
    script.exe = exe
    return script


def run(**kw):
    return CodexCliProvider().run("extract", "PROMPT", schema=SCHEMA, **kw)


def test_success_builds_exact_command(env, monkeypatch):
    monkeypatch.setenv("LIFE_CODEX_LEAN", "0")
    env.steps = [(0, good_events(), "", GOOD)]
    r = run(tier="high", files={"sources/1.txt": "본문"})
    assert r.data == {"n": 7}
    assert (r.tier, r.model, r.tokens) == ("high", "gpt-6.2-astra", 21665 + 803)
    assert r.workdir is not None and r.workdir.parent == env.home / "work"
    assert r.workdir.name.startswith("extract-")
    assert len(env.launches) == 1

    launch = env.launches[0]
    wd = str(r.workdir)
    assert launch["args"] == [
        str(env.exe), "exec", "--json",
        "--ignore-user-config", "--ignore-rules", "--ephemeral", "--skip-git-repo-check",
        "-s", "read-only",
        "-m", "gpt-6.2-astra",
        "-c", "model_reasoning_effort=medium",
        "-c", "web_search=disabled",
        "-C", wd,
        "--output-schema", str(r.workdir / "schema.json"),
        "--color", "never",
        "-",
    ]  # fmt: skip
    assert "-o" not in launch["args"]  # the Store app cannot write files under %LOCALAPPDATA%\Life
    full = "PROMPT\n\n=== 파일 시작: sources/1.txt ===\n본문\n=== 파일 끝: sources/1.txt ==="
    assert launch["stdin"] == full.encode("utf-8")
    assert (r.workdir / "prompt.md").read_text(encoding="utf-8") == full
    assert (r.workdir / "out.json").read_text(encoding="utf-8") == GOOD
    assert json.loads((r.workdir / "schema.json").read_text(encoding="utf-8")) == SCHEMA
    log = (r.workdir / "run.log").read_text(encoding="utf-8")
    assert "turn.completed" in log

    kw = launch["kw"]
    assert kw["stdin"] == subprocess.PIPE and kw["stdout"] == subprocess.PIPE
    assert kw["stderr"] == subprocess.PIPE
    assert kw["env"]["NO_COLOR"] == "1"
    assert kw["env"]["PATH"] == os.environ["PATH"]
    # no console window on Windows; a process group of its own elsewhere (so a stop ends its helpers)
    assert {k: kw[k] for k in codex_cli.SPAWN} == codex_cli.SPAWN
    assert codex_cli.SPAWN in ({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}, {"start_new_session": True})
    assert launch["timeout"] == 900


def test_lean_mode_turns_off_codex_instructions_and_tools(env):
    env.steps = [(0, good_events(), "", GOOD)]
    r = run()
    args = env.launches[0]["args"]
    wd = str(r.workdir)
    # the lean options sit between the model options and the working folder
    assert args[:args.index("-C")][-1] != "web_search=disabled"
    instructions = env.home / "work" / "codex-instructions.md"
    assert f'model_instructions_file="{str(instructions).replace(chr(92), "/")}"' in args
    assert instructions.read_text(encoding="utf-8") == codex_cli.LEAN_INSTRUCTIONS
    for item in codex_cli.LEAN_CONFIG:
        assert args[args.index(item) - 1] == "-c"
    for name in ("shell_tool", "unified_exec", "multi_agent", "code_mode_host"):
        assert args[args.index(name) - 1] == "--disable"
    assert args[-7:] == ["-C", wd, "--output-schema", str(r.workdir / "schema.json"),
                         "--color", "never", "-"]


def test_lean_mode_that_does_not_start_falls_back_to_plain_mode(env):
    env.steps = [(2, "", "error: unexpected argument '--disable'", None), (0, good_events(), "", GOOD)]
    assert run().data == {"n": 7}
    first, second = (launch["args"] for launch in env.launches)
    assert "--disable" in first and "--disable" not in second
    # and the next run starts in plain mode at once
    env.steps = [(0, good_events(), "", GOOD)]
    run()
    assert "--disable" not in env.launches[2]["args"]


def test_lean_mode_is_kept_when_the_model_answered_badly(env):
    env.steps = [(1, good_events() , "", None), (0, good_events(), "", GOOD)]
    run()
    assert all("--disable" in launch["args"] for launch in env.launches)


def test_usage_of_every_attempt_is_logged(env):
    from life.core.llm import usage

    env.steps = [(0, good_events(100, 10), "", "{bad"), (0, good_events(200, 20), "", GOOD)]
    run(tier="fast")  # an old grade name still works: fast and mid are 일반 now
    rows = usage.entries()
    assert [(r["input"], r["output"], r["ok"], r["task"], r["tier"]) for r in rows] == [
        (100, 10, False, "extract", "normal"), (200, 20, True, "extract", "normal")]
    assert usage.tokens_today() == 330


def test_usage_of_events_reads_cached_and_reasoning_tokens():
    events = [{"type": "turn.completed", "usage": {"input_tokens": 9, "cached_input_tokens": 4,
                                                    "output_tokens": 3, "reasoning_output_tokens": 2}}]
    assert codex_cli.usage_of(events) == {"input": 9, "cached": 4, "output": 3, "reasoning": 2}
    assert codex_cli.usage_of([{"type": "turn.started"}]) is None


@pytest.mark.parametrize(
    "tier,model,effort",
    [("normal", "gpt-6.2-sol", "medium"), ("high", "gpt-6.2-astra", "medium"), ("smart", "gpt-6.2-astra", "medium")],
)
def test_model_and_effort_follow_tier(env, tier, model, effort):
    env.steps = [(0, "", "", GOOD)]
    run(tier=tier)
    args = env.launches[0]["args"]
    assert args[args.index("-m") + 1] == model
    assert f"model_reasoning_effort={effort}" in args


def test_models_come_from_the_model_setup(env):
    from life.core.llm import models

    setups = models.load()
    setups["codex"].models["normal"] = ("my-model", "high")
    models.save(setups)
    env.steps = [(0, "", "", GOOD)]
    r = run(tier="normal")
    args = env.launches[0]["args"]
    assert r.model == "my-model"
    assert args[args.index("-m") + 1] == "my-model"
    assert "model_reasoning_effort=high" in args


def test_no_files_sends_prompt_unchanged(env):
    env.steps = [(0, "", "", GOOD)]
    run()
    assert env.launches[0]["stdin"] == b"PROMPT"


def test_output_is_decoded_with_replacement(env, monkeypatch):
    env.steps = [(0, "", "", GOOD)]
    original = env.popen

    def popen(args, **kw):
        proc = original(args, **kw)
        real = proc.communicate

        def communicate(input=None, timeout=None):
            out, err = real(input=input, timeout=timeout)
            return out + b"\xff\xfe broken", err

        proc.communicate = communicate
        return proc

    monkeypatch.setattr(codex_cli.subprocess, "Popen", popen)
    r = run()
    assert "broken" in (r.workdir / "run.log").read_text(encoding="utf-8")


def test_invalid_json_twice_raises_after_two_attempts(env):
    env.steps = [(0, "oops", "", "{not json")]
    with pytest.raises(LLMOutputError) as exc:
        run()
    assert len(env.launches) == 2
    assert "PROMPT" not in str(exc.value)
    assert env.launches[0]["stdin"] == env.launches[1]["stdin"]


def test_no_answer_twice(env):
    env.steps = [(0, "", "", None)]
    with pytest.raises(LLMOutputError):
        run()
    assert len(env.launches) == 2


def test_final_message_is_the_last_agent_message():
    events = [
        {"type": "item.completed", "item": {"type": "error", "message": "Code Mode is unavailable"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "first"}},
        {"type": "item.completed", "item": {"type": "reasoning", "text": "thinking"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"n": 1}'}},
        {"type": "turn.completed", "usage": {"input_tokens": 1}},
    ]
    assert codex_cli.final_message(events) == '{"n": 1}'
    assert codex_cli.final_message([{"type": "turn.started"}]) is None


def test_harmless_error_item_does_not_spoil_a_good_answer(env):
    out = ev({"type": "item.completed",
              "item": {"type": "error", "message": "Code Mode is unavailable because ..."}})
    env.steps = [(0, out + good_events(), "", None)]
    assert run().data == {"n": 7}
    assert len(env.launches) == 1


def test_nonzero_exit_twice_raises_llm_error_with_event_text(env):
    env.steps = [(1, error_events("Model metadata for `x` not found."), "", GOOD)]
    with pytest.raises(LLMError) as exc:
        run()
    assert not isinstance(exc.value, LLMOutputError)
    assert len(env.launches) == 2
    assert "Model metadata for `x` not found." in str(exc.value)
    assert "1" in str(exc.value)


def test_nonzero_exit_message_is_cut_to_500_chars(env):
    env.steps = [(1, error_events("e" * 2000), "", None)]
    with pytest.raises(LLMError) as exc:
        run()
    assert str(exc.value).count("e") < 600 and "e" * 500 in str(exc.value)


def test_nonzero_exit_then_success(env):
    env.steps = [(1, error_events("flaky"), "", GOOD), (0, good_events(10, 5), "", GOOD)]
    r = run()
    assert r.data == {"n": 7} and r.tokens == 15
    assert len(env.launches) == 2


def test_tokens_sum_over_turn_completed_events(env):
    two = good_events(1, 2) + ev({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 20}})
    env.steps = [(0, two, "", GOOD)]
    assert run().tokens == 33


def test_non_json_stdout_lines_are_ignored(env):
    env.steps = [(0, "garbage\n[1, 2]\n{broken\n" + good_events(1, 1), "", GOOD)]
    assert run().tokens == 2


def test_exit_code_nonzero_with_valid_out_json_is_not_success(env):
    env.steps = [(2, "", "", GOOD)]
    with pytest.raises(LLMError):
        run()


def test_schema_violation_then_good_answer_retries_once(env):
    env.steps = [(0, "", "", json.dumps({"n": "seven"})), (0, good_events(2, 3), "", GOOD)]
    r = run()
    assert r.data == {"n": 7}
    assert len(env.launches) == 2
    assert r.tokens == 5


def test_answer_of_a_failed_attempt_does_not_count_later(env):
    # attempt 1 gives a valid answer but exits 1; attempt 2 exits 0 and gives nothing:
    # the earlier answer must not count as success
    env.steps = [(1, error_events("x"), "", GOOD), (0, "", "", None)]
    with pytest.raises(LLMOutputError):
        run()
    assert len(env.launches) == 2


@pytest.mark.parametrize(
    "text",
    [
        "You've hit your usage limit",
        "rate limit exceeded",
        "Quota exceeded for this plan",
        "Too Many Requests",
        "HTTP 429 returned",
    ],
)
def test_quota_text_in_error_event_raises_quota_error_without_retry(env, text):
    env.steps = [(1, error_events(text), "", None)]
    with pytest.raises(LLMQuotaError):
        run()
    assert len(env.launches) == 1


def test_quota_text_in_turn_failed_only(env):
    out = ev({"type": "turn.failed", "error": {"message": "usage limit reached"}})
    env.steps = [(1, out, "", None)]
    with pytest.raises(LLMQuotaError):
        run()


def test_quota_text_in_stderr_counts(env):
    env.steps = [(1, "", "usage limit reached", None)]
    with pytest.raises(LLMQuotaError):
        run()
    assert len(env.launches) == 1


def test_quota_text_in_agent_message_is_not_quota(env):
    out = ev({"type": "item.completed", "item": {"type": "agent_message", "text": "quota 429 rate limit"}})
    env.steps = [(1, out, "", None)]
    with pytest.raises(LLMError) as exc:
        run()
    assert not isinstance(exc.value, LLMQuotaError)
    assert len(env.launches) == 2


def test_quota_text_in_non_event_stdout_line_is_not_quota(env):
    env.steps = [(1, "usage limit reached\nHTTP 429\n", "", None)]
    with pytest.raises(LLMError) as exc:
        run()
    assert not isinstance(exc.value, LLMQuotaError)
    assert len(env.launches) == 2


def test_quota_check_ignores_successful_runs(env):
    env.steps = [(0, good_events() + "quota\n", "", GOOD)]
    assert run().data == {"n": 7}


def test_quota_text_after_a_failed_first_attempt(env):
    env.steps = [(1, error_events("flaky"), "", None), (1, error_events("usage limit"), "", None)]
    with pytest.raises(LLMQuotaError):
        run()
    assert len(env.launches) == 2


def test_number_429_inside_larger_number_is_not_quota(env):
    env.steps = [(1, error_events("code 14290"), "", None)]
    with pytest.raises(LLMError) as exc:
        run()
    assert not isinstance(exc.value, LLMQuotaError)
    assert len(env.launches) == 2


def test_exception_messages_do_not_contain_prompt_text(env):
    secret = "SECRET-DOCUMENT-TEXT"
    for step, exc_type in [((0, "", "", "{bad"), LLMOutputError), ((0, "", "", json.dumps({"n": secret})), LLMOutputError),
                           ((1, "", "", None), LLMError)]:
        env.steps = [step]
        with pytest.raises(exc_type) as exc:
            CodexCliProvider().run("extract", secret, schema=SCHEMA, files={"a": secret})
        assert secret not in str(exc.value)


def test_timeout_kills_process_tree_and_raises(env, monkeypatch):
    monkeypatch.setattr(codex_cli.sys, "platform", "win32")
    env.steps = ["timeout"]
    with pytest.raises(LLMError) as exc:
        run(timeout=5)
    assert not isinstance(exc.value, LLMOutputError)
    assert len(env.launches) == 1  # no retry
    assert env.launches[0]["timeout"] == 5
    assert ["taskkill", "/PID", "4242", "/T", "/F"] in env.runs
    assert env.killed == [4242]


def test_a_stopped_call_kills_the_process_and_is_not_retried(env, monkeypatch):
    from life.core.llm import cancel
    from life.core.llm.provider import LLMCancelled

    monkeypatch.setattr(codex_cli.sys, "platform", "win32")
    env.steps = ["block"]
    event = threading.Event()
    threading.Timer(0.1, event.set).start()
    with cancel.watching(event), pytest.raises(LLMCancelled):
        run()
    assert len(env.launches) == 1 and env.killed == [4242]
    assert ["taskkill", "/PID", "4242", "/T", "/F"] in env.runs


def test_tokens_none_when_absent(env):
    env.steps = [(0, "nothing", "", GOOD)]
    assert run().tokens is None


# --- executable lookup -----------------------------------------------------------------------


@pytest.fixture
def lookup(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LIFE_CODEX_EXE", raising=False)
    monkeypatch.setattr(codex_cli, "_exe_cache", None)
    calls = []
    monkeypatch.setattr(codex_cli.shutil, "which", lambda name: None)

    def fake_run(args, **kw):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    return calls


def test_lookup_prefers_configured_exe(lookup, tmp_path, monkeypatch):
    configured = tmp_path / "mine.exe"
    configured.write_text("x", encoding="utf-8")
    other = tmp_path / "other.exe"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setenv("LIFE_CODEX_EXE", str(configured))
    monkeypatch.setattr(codex_cli.shutil, "which", lambda name: str(other))
    assert codex_cli.find_codex_exe() == configured
    assert lookup == []


def test_lookup_skips_configured_exe_that_does_not_exist(lookup, tmp_path, monkeypatch):
    other = tmp_path / "other.exe"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setenv("LIFE_CODEX_EXE", str(tmp_path / "gone.exe"))
    monkeypatch.setattr(codex_cli.shutil, "which", lambda name: str(other))
    assert codex_cli.find_codex_exe() == other


def test_lookup_uses_path_before_powershell(lookup, tmp_path, monkeypatch):
    other = tmp_path / "which.exe"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setattr(codex_cli.shutil, "which", lambda name: str(other) if name == "codex" else None)
    assert codex_cli.find_codex_exe() == other
    assert lookup == []


def test_lookup_falls_back_to_appx_package(lookup, tmp_path, monkeypatch):
    install = tmp_path / "pkg"
    exe = install / "app" / "resources" / "codex.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x", encoding="utf-8")
    calls = []

    def fake_run(args, **kw):
        calls.append((list(args), kw))
        return subprocess.CompletedProcess(args, 0, stdout=f"{install}\r\n", stderr="")

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    assert codex_cli.find_codex_exe() == exe
    args, kw = calls[0]
    assert args[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
    assert "Get-AppxPackage -Name OpenAI.Codex" in args[4]
    assert kw["timeout"] <= 60 and "shell" not in kw


def test_lookup_uses_pwsh_when_powershell_is_missing(lookup, tmp_path, monkeypatch):
    install = tmp_path / "pkg"
    exe = install / "app" / "resources" / "codex.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x", encoding="utf-8")
    shells = []

    def fake_run(args, **kw):
        shells.append(args[0])
        if args[0] == "powershell.exe":
            raise FileNotFoundError(args[0])
        return subprocess.CompletedProcess(args, 0, stdout=str(install), stderr="")

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    assert codex_cli.find_codex_exe() == exe
    assert shells == ["powershell.exe", "pwsh"]


def test_lookup_raises_korean_error_when_nothing_found(lookup):
    with pytest.raises(LLMError) as exc:
        codex_cli.find_codex_exe()
    assert "Codex" in str(exc.value) and "필요" in str(exc.value)


def test_lookup_error_when_appx_install_location_has_no_exe(lookup, tmp_path, monkeypatch):
    monkeypatch.setattr(
        codex_cli.subprocess,
        "run",
        lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=str(tmp_path / "empty"), stderr=""),
    )
    with pytest.raises(LLMError):
        codex_cli.find_codex_exe()


def test_lookup_error_when_powershell_times_out(lookup, monkeypatch):
    def fake_run(args, **kw):
        raise subprocess.TimeoutExpired(args, 1)

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    with pytest.raises(LLMError):
        codex_cli.find_codex_exe()


def test_lookup_is_cached_and_re_resolved_when_path_vanishes(lookup, tmp_path, monkeypatch):
    first = tmp_path / "first.exe"
    first.write_text("x", encoding="utf-8")
    second = tmp_path / "second.exe"
    second.write_text("x", encoding="utf-8")
    seen = []

    def which(name):
        seen.append(name)
        return str(first if len(seen) == 1 else second)

    monkeypatch.setattr(codex_cli.shutil, "which", which)
    assert codex_cli.find_codex_exe() == first
    assert codex_cli.find_codex_exe() == first
    assert len(seen) == 1
    first.unlink()
    assert codex_cli.find_codex_exe() == second
    assert len(seen) == 2


def test_run_without_codex_raises_llm_error_before_creating_workdir(lookup, tmp_path):
    with pytest.raises(LLMError):
        run()
    assert not (tmp_path / "home" / "work").exists() or not list((tmp_path / "home" / "work").iterdir())


# --- lock ------------------------------------------------------------------------------------


def test_lock_file_is_created_and_released_after_success(env):
    env.steps = [(0, "", "", GOOD)]
    run()
    assert (env.home / "llm.lock").exists()
    # a second run can take the lock again
    env.steps = [(0, "", "", GOOD)]
    assert run().data == {"n": 7}


def test_lock_released_after_failure(env):
    env.steps = [(1, error_events("usage limit"), "", None)]
    with pytest.raises(LLMQuotaError):
        run()
    env.steps = [(0, "", "", GOOD)]
    assert run().data == {"n": 7}


def test_lock_released_after_timeout(env):
    env.steps = ["timeout"]
    with pytest.raises(LLMError):
        run(timeout=1)
    env.steps = [(0, "", "", GOOD)]
    assert run().data == {"n": 7}


def test_lock_held_by_someone_else_gives_llm_error(env):
    env.home.mkdir(parents=True, exist_ok=True)
    holder = open(env.home / "llm.lock", "a+b")
    try:
        codex_cli._try_lock(holder)
        env.steps = [(0, "", "", GOOD)]
        with pytest.raises(LLMError) as exc:
            run(timeout=0)
        assert not isinstance(exc.value, LLMOutputError)
        assert env.launches == []
    finally:
        codex_cli._unlock(holder)
        holder.close()


def test_lock_polls_every_second_until_free(env, monkeypatch):
    attempts = {"n": 0}
    sleeps = []

    def fake_try_lock(fh):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("locked")

    monkeypatch.setattr(codex_cli, "_try_lock", fake_try_lock)
    monkeypatch.setattr(codex_cli, "_unlock", lambda fh: None)
    monkeypatch.setattr(codex_cli.time, "sleep", lambda s: sleeps.append(s))
    env.steps = [(0, "", "", GOOD)]
    assert run().data == {"n": 7}
    assert sleeps == [1, 1]


def test_lock_wait_gives_up_after_timeout(env, monkeypatch):
    clock = {"t": 0.0}
    monkeypatch.setattr(codex_cli, "_try_lock", lambda fh: (_ for _ in ()).throw(OSError("locked")))
    monkeypatch.setattr(codex_cli.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(codex_cli.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    with pytest.raises(LLMError):
        run(timeout=3)
    assert clock["t"] == 3.0
    assert env.launches == []


# --- cleanup ---------------------------------------------------------------------------------


def test_cleanup_workdirs_removes_only_old_directories(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFE_HOME", str(tmp_path))
    work = tmp_path / "work"
    old = work / "old"
    new = work / "new"
    old.mkdir(parents=True)
    new.mkdir()
    (old / "f.txt").write_text("x", encoding="utf-8")
    past = time.time() - 4 * 86400
    os.utime(old, (past, past))
    assert cleanup_workdirs() == 1
    assert not old.exists() and new.exists()


def test_provider_cleans_up_once_per_process(env, monkeypatch):
    monkeypatch.setattr(codex_cli, "_cleaned", False)
    calls = []
    monkeypatch.setattr(codex_cli, "cleanup_workdirs", lambda *a, **k: calls.append(1) or 0)
    env.steps = [(0, "", "", GOOD)]
    run()
    run()
    assert calls == [1]


def test_pictures_go_before_the_options_never_next_to_the_prompt_dash(env, monkeypatch, tmp_path):
    monkeypatch.setenv("LIFE_CODEX_LEAN", "0")
    env.steps = [(0, good_events(), "", GOOD)]
    one, two = tmp_path / "a.jpg", tmp_path / "b.png"
    one.write_bytes(b"\xff\xd8\xff")
    two.write_bytes(b"\x89PNG")
    run(images=[one, two])
    args = env.launches[0]["args"]
    i = args.index("-i")
    assert args[i:i + 4] == ["-i", str(one.resolve()), "-i", str(two.resolve())]
    assert args[i + 4] == "-s" and args[-1] == "-"
    assert args.count("-i") == 2