"""Runs one function of an app's code in its own process: python -m life.tools.toolkit.run <request.json>.

The request (written by life.tools.appkit.runner) is the one life_app.run.execute reads, with the seed
of a test run; the answer goes to <request>.out.json. An app's container runs the same execute with
life_app.remote.Ctx instead (python -m life_app.run). docs/impl/21-tools-toolkit.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(request_path: str) -> int:
    from life.tools.toolkit import Ctx
    from life_app.run import execute

    req = json.loads(Path(request_path).read_text(encoding="utf-8"))
    out = execute(req, lambda r: Ctx(app=r["app"], member_id=r["member_id"], folder=Path(r["folder"]),
                                     test=bool(r["test"]), seed=r.get("seed")))
    Path(request_path + ".out.json").write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
