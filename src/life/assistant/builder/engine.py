"""The app-making engine: one turn of Claude Code in a container. docs/impl/42-assistant-builder.md section 10

A turn is `docker run --rm -i` of the `life-dev` image (docker/dev.Dockerfile: the app image, the Claude
Agent SDK with its Claude Code, and docker/dev/drive.py). The request goes in on stdin; every line that
comes out is one event (drive.py says which). Mounted: the draft folder (the app's files, read and
written) at /work/app, and `<life home>/dev/claude` at the container's ~/.claude, which holds the guides
(CLAUDE.md and the life-app skill, written fresh before each turn) and Claude Code's sessions, so the next
turn, in a new container, resumes the same session. No container waits between turns.

Sign-in: `<life home>/secrets/claude-code.token` (made by `claude setup-token`: the subscription), else
the Claude API key life already has. The value goes to docker through the environment only (`-e NAME`),
never on a command line, in a file the container sees, or in a log.

Stopping: the chat's 멈추기 kills the container (life.core.llm.cancel)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from life.core import config
from life.core.llm import cancel
from life.tools.appkit import containers

log = logging.getLogger("life.builder.engine")

ROOT = containers.ROOT
DOCKERFILE = ROOT / "docker" / "dev.Dockerfile"
DRIVER = ROOT / "docker" / "dev" / "drive.py"
GUIDE = Path(__file__).resolve().parent / "guide"
PROMPTS = Path(__file__).resolve().parent / "prompts"
TOOLKIT_GUIDE = ROOT / "src" / "life" / "tools" / "toolkit" / "toolkit.md"
TOKEN_FILE = "claude-code.token"
TURN_SECONDS = 1800  # one turn: a build with its own trial runs can take a while
MAX_TURNS = 200
EVENT_CHARS = 20_000
DEFAULT_MODEL = "opus"

_state = {"building": False, "build_error": None}
_lock = threading.Lock()


def dev_home() -> Path:
    return config.home() / "dev"


def claude_dir() -> Path:
    """The container's ~/.claude: the guides and Claude Code's sessions (kept: a fix resumes them)."""
    return dev_home() / "claude"


def drafts_dir() -> Path:
    return dev_home() / "drafts"


def new_draft() -> str:
    """A fresh draft folder's name: the app's files while it is planned, built and checked."""
    name = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
    (drafts_dir() / name).mkdir(parents=True, exist_ok=True)
    return name


def draft_path(name: str) -> Path:
    if not re.fullmatch(r"[0-9A-Za-z_-]{1,64}", name or ""):
        raise ValueError("bad draft name")
    path = drafts_dir() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---- sign-in, image, whether the engine can run ----------------------------------------------------

def auth_env() -> dict[str, str]:
    """The sign-in for Claude Code, as environment variables (empty when there is none)."""
    path = config.secrets_dir() / TOKEN_FILE
    if path.is_file():
        token = path.read_text(encoding="utf-8-sig").strip()
        if token:
            return {"CLAUDE_CODE_OAUTH_TOKEN": token}
    from life.core.llm import claude_api

    key = claude_api.api_key()
    return {"ANTHROPIC_API_KEY": key} if key else {}


def image() -> str:
    """The dev image's name: changes with the app image, the Dockerfile and the driver."""
    h = hashlib.sha256(containers.image().encode())
    for path in (DOCKERFILE, DRIVER):
        h.update(b"\n" + path.read_bytes().replace(b"\r", b""))
    return f"life-dev:{h.hexdigest()[:12]}"


def build_image() -> bool:
    """Build the app image (when missing) and the dev image on it. Minutes the first time."""
    base = containers.image()
    if not containers.image_ready(base) and not containers.build(base):
        _state["build_error"] = containers._state.get("build_error")
        return False
    exe = containers.docker() or "docker"
    try:
        out = subprocess.run([exe, "build", "-f", str(DOCKERFILE), "--build-arg", f"BASE={base}", "-t", image(),
                              str(ROOT)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=containers.BUILD_TIMEOUT, **containers._quiet())
    except (OSError, subprocess.SubprocessError) as exc:
        _state["build_error"] = str(exc)
        return False
    _state["build_error"] = None if out.returncode == 0 else (out.stderr or out.stdout)[-2000:]
    if out.returncode:
        log.warning("building %s failed: %s", image(), _state["build_error"])
    return out.returncode == 0


def prepare() -> None:
    """Build the images in the background when they are not there yet."""
    with _lock:
        if _state["building"]:
            return
        _state["building"] = True

    def work() -> None:
        try:
            if not containers.image_ready(image()):
                build_image()
        finally:
            _state["building"] = False

    threading.Thread(target=work, name="life-dev-image", daemon=True).start()


def why_not() -> str | None:
    """None when an app can be made with Claude Code now; else why not, in words for the member."""
    mode = config.settings().app_builder
    if mode == "classic":
        return "설정에서 옛 앱 빌더를 쓰게 했어요."
    if not auth_env():
        return "Claude Code 로그인이 없어요(secrets의 claude-code.token이나 Claude API 키)."
    if not containers.engine_alive():
        return "Docker가 꺼져 있어요."
    if not containers.image_ready(image()):
        prepare()
        return "앱 만들기 이미지를 준비하고 있어요. 처음 한 번은 몇 분 걸려요."
    return None


def warm() -> None:
    """At start-up: build the image in the background when it will be wanted (the first app is quicker)."""
    def work() -> None:
        try:
            if config.settings().app_builder != "classic" and auth_env():
                why_not()  # starts the build when the image is missing
        except Exception:  # noqa: BLE001
            log.exception("warming the app-making engine failed")

    threading.Thread(target=work, name="life-dev-warm", daemon=True).start()


def use_engine() -> bool:
    """Whether a build goes to Claude Code (settings app_builder: auto | claude | classic)."""
    mode = config.settings().app_builder
    if mode == "classic":
        return False
    return why_not() is None


# ---- the guides the session reads -------------------------------------------------------------------

def _section(text: str, start: str, end: str | None) -> str:
    """The part of a prompt from the heading `start` up to the heading `end` (not included)."""
    i = text.find(start)
    if i < 0:
        return ""
    j = text.find(end, i + len(start)) if end else -1
    return text[i:j if j >= 0 else None].strip()


def guides() -> dict[str, str]:
    """{path under ~/.claude: text}: CLAUDE.md and the life-app skill with its references, taken from the
    same rules the classic builder's prompts carry (one source)."""
    build = (PROMPTS / "build.md").read_text(encoding="utf-8")
    screen = (PROMPTS / "build_screen.md").read_text(encoding="utf-8")
    spec = "\n\n".join(s for s in (
        "# 설계도(spec.json)와 미리 채울 기록(seed.json)",
        _section(build, "## 설계도(spec)", "## 설계 규칙"),
        _section(build, "## 설계 규칙", "## 가족과 같이 쓸지"),
        _section(build, "## 서버 코드 (자동으로 하는 일)", "## 기획서에 보여 줄 기능").replace(
            "{{toolkit_short}}", "(toolkit.md 참고)"),
        _section(build, "## 미리 채울 기록(seed)", "## 화면이 할 일").replace(
            "collection(묶음 key)과 values_json(칸 key를 키로 하는 JSON 객체 글자)",
            'seed.json은 [{"collection": 묶음 key, "values": {칸 key: 값}}] 모양'),
    ) if s)
    screen_md = "# 화면(screen.html)\n\n" + _section(screen, "## 화면이 도는 곳", "## 설계도")
    return {
        "CLAUDE.md": (GUIDE / "CLAUDE.md").read_text(encoding="utf-8"),
        "skills/life-app/SKILL.md": (GUIDE / "SKILL.md").read_text(encoding="utf-8"),
        "skills/life-app/spec.md": spec,
        "skills/life-app/screen.md": screen_md,
        "skills/life-app/toolkit.md": TOOLKIT_GUIDE.read_text(encoding="utf-8"),
    }


def write_guides() -> None:
    home = claude_dir()
    for rel, text in guides().items():
        path = home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")


# ---- one turn -----------------------------------------------------------------------------------------

def command(name: str, draft: Path, env_names: list[str]) -> list[str]:
    """The docker run line of one turn (env values come from the environment, never this line)."""
    args = [containers.docker() or "docker", "run", "--rm", "-i", "--name", name, *containers.labels(),
            "--memory", "4g", "--cpus", "2", "--pids-limit", "1024", "--shm-size", "512m",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "-e", "TZ=Asia/Seoul"]
    for env_name in env_names:
        args += ["-e", env_name]
    args += ["-v", f"{containers.host_path(draft)}:/work/app",
             "-v", f"{containers.host_path(claude_dir())}:/home/app/.claude"]
    return args + [image(), "python", "-X", "utf8", "/opt/dev/drive.py"]


def _kill(name: str, proc: subprocess.Popen) -> None:
    try:
        subprocess.run([containers.docker() or "docker", "kill", name], capture_output=True, timeout=30,
                       **containers._quiet())
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.poll() is None:
        proc.kill()


def run_turn(draft: str, *, prompt: str, mode: str, session: str | None = None,
             progress: Callable[[str, str], None] | None = None, append: str = "",
             model: str | None = None, timeout: int = TURN_SECONDS) -> dict:
    """One turn of Claude Code on a draft. {session, say, ask, plan, error, cost, turns}: `ask` is the
    questions it asked (AskUserQuestion), `plan` the plan it showed (ExitPlanMode), `say` the last thing
    it said. `progress(kind, text)` is called for every tool it uses. Never raises for the session's
    faults; LLMCancelled passes through when the member stops it."""
    folder = draft_path(draft)
    write_guides()
    auth = auth_env()
    name = f"life-dev-{secrets.token_hex(5)}"
    request = {"prompt": prompt, "mode": mode, "session": session, "append": append,
               "model": model or config.settings().app_builder_model or DEFAULT_MODEL, "max_turns": MAX_TURNS}
    out: dict = {"session": session, "say": "", "ask": None, "plan": None, "error": None, "cost": None,
                 "turns": None}
    cancel.check()
    try:
        proc = subprocess.Popen(command(name, folder, sorted(auth)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=str(folder), env={**os.environ, **auth},
                                **containers._quiet())
    except OSError as exc:
        out["error"] = f"앱 만들기 컨테이너를 띄우지 못했어요: {exc}"
        return out
    errors: list[bytes] = []
    reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
    reader.start()
    timed_out = threading.Event()

    def on_timeout() -> None:
        timed_out.set()
        _kill(name, proc)

    timer = threading.Timer(timeout, on_timeout)
    timer.start()
    ended = False
    try:
        with cancel.on_cancel(lambda: _kill(name, proc)):
            proc.stdin.write(json.dumps(request, ensure_ascii=False).encode("utf-8"))
            proc.stdin.close()
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("{"):
                    continue
                try:
                    event = json.loads(line[:EVENT_CHARS * 5])
                except ValueError:
                    continue
                kind = event.get("type")
                if kind == "session":
                    out["session"] = event.get("id") or out["session"]
                elif kind == "progress" and progress:
                    progress(str(event.get("kind") or ""), str(event.get("text") or "")[:120])
                elif kind == "say":
                    out["say"] = str(event.get("text") or "")[:EVENT_CHARS]
                elif kind == "ask":
                    out["ask"] = event.get("questions") or []
                elif kind == "plan":
                    out["plan"] = str(event.get("text") or "")[:EVENT_CHARS * 3]
                elif kind == "end":
                    ended = True
                    out.update(session=event.get("session") or out["session"], cost=event.get("cost"),
                               turns=event.get("turns"), error=event.get("error"))
            proc.wait(timeout=60)
    finally:
        timer.cancel()
        if proc.poll() is None:
            _kill(name, proc)
    cancel.check()
    if not ended:
        reader.join(timeout=5)
        tail = b"".join(errors).decode("utf-8", "replace")[-800:]
        out["error"] = out["error"] or (f"{timeout // 60}분 안에 끝나지 않았어요." if timed_out.is_set()
                                        else "Claude Code가 답 없이 끝났어요.")
        log.warning("dev turn ended without its last line (exit %s): %s", proc.returncode, tail)
    return out
