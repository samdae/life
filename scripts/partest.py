"""Run the tests in several processes at once and print one summary.

    python scripts/partest.py            every test, 8 processes
    python scripts/partest.py -n 4 tests/apps tests/core
    python scripts/partest.py -k chat    (other arguments go to pytest)

Each process gets whole test files (the biggest first, to the least loaded process), so a file's
tests still run in order. The exit code is 0 only when every process passed.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str]) -> int:
    workers, paths, extra = 8, [], []
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "-n":
            workers = int(args.pop(0))
        elif a.startswith("-"):
            extra.append(a)
            if a in ("-k", "-m") and args:
                extra.append(args.pop(0))
        else:
            paths.append(a)
    files: list[Path] = []
    for p in paths or ["tests"]:
        path = ROOT / p
        files += sorted(path.rglob("test_*.py")) if path.is_dir() else [path]
    files.sort(key=lambda f: -f.stat().st_size)
    shards: list[list[Path]] = [[] for _ in range(max(1, min(workers, len(files))))]
    loads = [0] * len(shards)
    for f in files:
        i = loads.index(min(loads))
        shards[i].append(f)
        loads[i] += f.stat().st_size
    started = time.monotonic()
    procs = [subprocess.Popen([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-x", *extra,
                               *[str(f.relative_to(ROOT)) for f in shard]],
                              cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                              errors="replace")
             for shard in shards if shard]
    failed = 0
    for i, proc in enumerate(procs):
        out, _ = proc.communicate()
        tail = [line for line in out.strip().splitlines() if line.strip()]
        if proc.returncode not in (0, 5):  # 5: no tests collected (a -k that matched nothing here)
            failed += 1
            print(f"--- process {i + 1} failed ---")
            print("\n".join(tail[-60:]))
        else:
            print(f"process {i + 1}: {tail[-1] if tail else 'no output'}")
    print(f"{'FAILED' if failed else 'ok'}: {len(procs)} processes, {time.monotonic() - started:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
