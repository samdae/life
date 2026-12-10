"""Run every test on Linux, in a container, to know life still runs there (docs/HOMESERVER.md).

    python scripts/linux_check.py            build the check image (Dockerfile.life, target check), run the tests
    python scripts/linux_check.py --server   also build the server image and see it answer /healthz
    python scripts/linux_check.py --server-only

Needs Docker (Docker Desktop on Windows). Nothing of the real life home goes in: the image has the
code and the tests, and the tests make their own homes. The exit code is 0 only when all passed.
"""
from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str, **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(args), flush=True)
    return subprocess.run(args, cwd=ROOT, **kw)


def check_tests() -> int:
    if run("docker", "build", "-f", "Dockerfile.life", "--target", "check", "-t", "life-check", ".").returncode:
        return 1
    return run("docker", "run", "--rm", "--shm-size=1g", "life-check").returncode


def check_server(port: int = 18054) -> int:
    if run("docker", "build", "-f", "Dockerfile.life", "-t", "life", ".").returncode:
        return 1
    name = "life-linux-check"
    run("docker", "rm", "-f", name, capture_output=True)
    if run("docker", "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:8054", "life").returncode:
        return 1
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3) as r:
                    print(f"server answered /healthz: {r.status}")
                    tools = run("docker", "exec", name, "sh", "-c",
                                "codex --version && claude --version && docker --version",
                                capture_output=True, text=True)
                    print(tools.stdout.strip() or tools.stderr.strip())
                    return 0 if r.status == 200 and tools.returncode == 0 else 1
            except OSError:
                time.sleep(1)
        print(run("docker", "logs", name, capture_output=True, text=True).stdout[-3000:])
        return 1
    finally:
        run("docker", "rm", "-f", name, capture_output=True)


def main(argv: list[str]) -> int:
    code = 0 if "--server-only" in argv else check_tests()
    if "--server" in argv or "--server-only" in argv:
        code = check_server() or code
    print("linux check:", "ok" if code == 0 else "FAILED")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
