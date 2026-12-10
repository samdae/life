"""A stand-in for docker/dev/drive.py in tests: plays the steps of the JSON file named by FAKE_DRIVE,
one per run (writes the step's files into the draft, its cwd, and prints its events), and logs each
request it got next to that file."""

import json
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
script = Path(os.environ["FAKE_DRIVE"])
req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
counter = script.with_suffix(".n")
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))
with script.with_suffix(".log").open("a", encoding="utf-8") as log:
    log.write(json.dumps({**req, "files": sorted(p.name for p in Path.cwd().iterdir())}, ensure_ascii=False) + "\n")
step = json.loads(script.read_text(encoding="utf-8"))[n]
for name, text in (step.get("files") or {}).items():
    Path(name).write_text(text, encoding="utf-8")
session = req.get("session") or f"s{n + 1}"
print(json.dumps({"type": "session", "id": session}))
for event in step.get("events") or []:
    print(json.dumps(event, ensure_ascii=False))
print(json.dumps({"type": "end", "session": session, "cost": 0.1, "turns": 3, "error": step.get("error")}))
