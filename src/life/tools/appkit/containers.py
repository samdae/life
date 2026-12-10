"""An app's code in a container: whether one can run, the image, and one run. docs/impl/22-tools-appkit.md
"Server code", docs/APP_CONTAINER.md

A run is `docker run --rm -i` of the app image with `python -m life_app.run`: the request on stdin, the
answer on stdout (life_app/run.py). Inside are only the app SDK, the app's code (read only) and its
`files/` and `state/` folders; the run reaches life through the app API (tools/appkit/api.py) with a
token that is good for this run alone. The container gets no port, no docker socket, no privileges,
and a cap on memory, CPU and processes.

Where life's app API is, for the container: `LIFE_APP_API` (`life serve` sets it to
`http://host.docker.internal:<port>`; compose.yaml to `http://life:8054`, with `LIFE_APP_NETWORK`,
the network both are on). Without it (tests, a command) there is no container runtime: the runner
uses a process. The app folders are given to docker as this machine's paths: under `LIFE_HOST_HOME`
when life itself runs in a container (compose.yaml), else as they are.

The image `life-app-base:<hash>` is built from docker/app-base.Dockerfile and the SDK; the hash
changes with either, so an SDK change makes a new image. It is built in the background the first time
life wants it (`prepare`); until it is there, runs use a process."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from life.core import config

log = logging.getLogger("life.apps.containers")

ROOT = Path(__file__).resolve().parents[4]  # the repository (src/life/tools/appkit -> root)
DOCKERFILE = ROOT / "docker" / "app-base.Dockerfile"
SDK = ROOT / "src" / "life_app"
ALIVE_SECONDS = 300  # how long a "the engine answers" stays believed
START_SECONDS = 30  # a container's start and end, on top of the code's own time limit
BUILD_TIMEOUT = 1800

_state = {"alive": None, "checked": 0.0, "building": False, "build_error": None}
_lock = threading.Lock()


def api_url() -> str | None:
    return os.environ.get("LIFE_APP_API") or None


def docker() -> str | None:
    return shutil.which("docker")


def _quiet() -> dict:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}


def engine_alive() -> bool:
    """Whether the Docker engine answers (believed for a few minutes)."""
    with _lock:
        if _state["alive"] is not None and time.monotonic() - _state["checked"] < ALIVE_SECONDS:
            return bool(_state["alive"])
    exe = docker()
    alive = False
    if exe:
        try:
            out = subprocess.run([exe, "version", "--format", "{{.Server.Version}}"], capture_output=True,
                                 text=True, timeout=15, **_quiet())
            alive = out.returncode == 0 and bool(out.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            alive = False
    with _lock:
        _state["alive"], _state["checked"] = alive, time.monotonic()
    return alive


def image() -> str:
    """The base image's name for this SDK and Dockerfile."""
    h = hashlib.sha256(DOCKERFILE.read_bytes())
    for path in sorted(SDK.rglob("*.py")):
        h.update(path.relative_to(SDK).as_posix().encode() + b"\n" + path.read_bytes().replace(b"\r", b""))
    return f"life-app-base:{h.hexdigest()[:12]}"


def image_ready(name: str | None = None) -> bool:
    exe = docker()
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "image", "inspect", "--format", "{{.Id}}", name or image()],
                             capture_output=True, text=True, timeout=30, **_quiet())
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0


def build(name: str | None = None) -> bool:
    """Build the base image now (minutes the first time: Chromium). True when it is there."""
    name = name or image()
    exe = docker()
    if not exe:
        return False
    log.info("building %s", name)
    try:
        out = subprocess.run([exe, "build", "-f", str(DOCKERFILE), "-t", name, str(ROOT)], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=BUILD_TIMEOUT, **_quiet())
    except (OSError, subprocess.SubprocessError) as exc:
        _state["build_error"] = str(exc)
        return False
    if out.returncode != 0:
        _state["build_error"] = (out.stderr or out.stdout)[-2000:]
        log.warning("building %s failed: %s", name, _state["build_error"])
        return False
    _state["build_error"] = None
    return True


def prepare() -> None:
    """Build the base image in the background when containers are wanted and it is not there yet."""
    if config.settings().app_runtime == "process" or not api_url() or not engine_alive():
        return
    with _lock:
        if _state["building"]:
            return
        _state["building"] = True

    def work() -> None:
        try:
            if not image_ready():
                build()
        finally:
            _state["building"] = False

    threading.Thread(target=work, name="life-app-image", daemon=True).start()


def why_not() -> str | None:
    """None when a run can go in a container now; else why not, in words for the member."""
    if not api_url():
        return "life 서버 밖에서는 앱을 컨테이너로 돌리지 않아요."
    if not engine_alive():
        return "Docker가 꺼져 있어요."
    if not image_ready():
        prepare()
        return "앱 실행 이미지를 준비하고 있어요."
    return None


def use_container() -> bool:
    """Whether this run goes in a container (settings app_runtime; 'auto' when one can)."""
    runtime = config.settings().app_runtime
    if runtime == "process":
        return False
    if runtime == "container":
        return True
    return why_not() is None


APP_DOCKERFILE = """FROM {base}
USER root
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm -rf /root/.cache
USER app
"""


def image_for(src: Path, app_id) -> str:
    """The image an app runs in: the base, or `life-app-<id>:<hash>` built on it when the app's source has
    a requirements.txt (built the first time; the hash is of the base and the requirements)."""
    base = image()
    req = Path(src) / "requirements.txt"
    if not req.is_file():
        return base
    h = hashlib.sha256(base.encode() + b"\n" + req.read_bytes().replace(b"\r", b"")).hexdigest()[:12]
    name = f"life-app-{app_id or 'test'}:{h}"
    if not image_ready(name):
        exe = docker() or "docker"
        out = subprocess.run([exe, "build", "-t", name, "-f", "-", str(src)],
                             input=APP_DOCKERFILE.format(base=base).encode("utf-8"), capture_output=True,
                             timeout=BUILD_TIMEOUT, **_quiet())
        if out.returncode != 0:
            raise RuntimeError("앱의 requirements.txt를 설치하지 못했어요: "
                               + (out.stderr or b"").decode("utf-8", "replace")[-800:])
    return name


def host_path(path: Path) -> str:
    """The path docker must be given for a folder of life's (life itself may be in a container)."""
    host_home = os.environ.get("LIFE_HOST_HOME")
    path = Path(path).resolve()
    if host_home:
        rel = path.relative_to(config.home().resolve())  # life is in a Linux container then
        return f"{host_home.rstrip('/')}/{rel.as_posix()}"
    return str(path)


BOOT = uuid.uuid4().hex[:12]  # this life process: a container of another one is a leftover


def home_id() -> str:
    """Which life home a container belongs to (one docker can serve a test life beside the real one)."""
    return hashlib.sha256(str(config.home().resolve()).encode("utf-8")).hexdigest()[:12]


def labels() -> list[str]:
    """The labels on every container this life starts (app runs and Claude Code turns)."""
    return ["--label", f"life.home={home_id()}", "--label", f"life.boot={BOOT}"]


def clean_up() -> list[str]:
    """Remove the containers of this home that an earlier life process started (it stopped while they ran;
    their run tokens died with it). Those of this process and of other homes stay. The ids removed."""
    exe = docker()
    if not exe or not api_url() or not engine_alive():
        return []
    try:
        out = subprocess.run([exe, "ps", "-a", "--filter", f"label=life.home={home_id()}",
                              "--format", '{{.ID}} {{.Label "life.boot"}}'], capture_output=True, text=True,
                             timeout=30, **_quiet())
    except (OSError, subprocess.SubprocessError):
        return []
    old = [line.split()[0] for line in out.stdout.splitlines()
           if line.strip() and (line.split() + [""])[1] != BOOT]
    if old:
        log.info("removing %d containers an earlier life left", len(old))
        subprocess.run([exe, "rm", "-f", *old], capture_output=True, timeout=60, **_quiet())
    return old


def command(name: str, *, src: Path, files: Path, state: Path, token: str, image_name: str | None = None) -> list[str]:
    """The docker run line of one run."""
    s = config.settings()
    args = [docker() or "docker", "run", "--rm", "-i", "--name", name, *labels(),
            "--memory", s.app_memory, "--cpus", s.app_cpus, "--pids-limit", "512", "--shm-size", "256m",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "-e", f"LIFE_API={api_url()}", "-e", f"LIFE_RUN_TOKEN={token}", "-e", "TZ=Asia/Seoul",
            "-v", f"{host_path(src)}:/app/src:ro", "-v", f"{host_path(files)}:/app/files",
            "-v", f"{host_path(state)}:/app/state"]
    network = os.environ.get("LIFE_APP_NETWORK")
    args += ["--network", network] if network else ["--add-host", "host.docker.internal:host-gateway"]
    return args + [image_name or image(), "python", "-X", "utf8", "-m", "life_app.run"]


def run(request: dict, *, src: Path, files: Path, state: Path, token: str, timeout: int) -> dict:
    """One run in a container. The answer as life_app.run gives it, or {"error": ...} when there is none."""
    from life_app.run import ANSWER

    name = f"life-app-{request['app'].get('id') or 'test'}-{uuid.uuid4().hex[:10]}"
    for folder in (files, state):
        folder.mkdir(parents=True, exist_ok=True)
    body = json.dumps({**request, "code_path": "/app/src/app.py", "folder": "/app"}, ensure_ascii=False)
    try:
        image_name = image_for(src, request["app"].get("id"))
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        return {"error": str(exc)}
    try:
        proc = subprocess.run(command(name, src=src, files=files, state=state, token=token, image_name=image_name),
                              input=body.encode("utf-8"), capture_output=True, timeout=timeout + START_SECONDS,
                              **_quiet())
    except subprocess.TimeoutExpired:
        subprocess.run([docker() or "docker", "kill", name], capture_output=True, timeout=30, **_quiet())
        return {"error": f"{timeout}초 안에 끝나지 않았어요.", "timeout": True}
    except OSError as exc:
        return {"error": f"컨테이너를 띄우지 못했어요: {exc}"}
    out = proc.stdout.decode("utf-8", "replace")
    # split("\n"), not splitlines(): that also breaks at the marker's own \x1e
    line = next((l for l in reversed(out.split("\n")) if l.startswith(ANSWER)), None)
    if line is None:
        tail = (proc.stderr or b"").decode("utf-8", "replace")[-1500:]
        return {"error": "앱 코드가 답 없이 끝났어요.", "traceback": tail}
    return json.loads(line[len(ANSWER):])
