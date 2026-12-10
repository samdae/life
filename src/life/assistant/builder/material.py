"""What the build prompts are given besides the request: the toolkit's guide and a sample of the
app's data. docs/impl/42-assistant-builder.md"""

from __future__ import annotations

import json
from pathlib import Path

import life
from life.tools.appkit import spec as app_spec

SEED_IN_SCREEN_PROMPT = 8  # records, then starter records, shown to the code and screen prompts


def toolkit_text() -> str:
    """toolkit.md: what an app's server code may use (life.tools.toolkit), as the prompts read it."""
    return (Path(life.__file__).resolve().parent / "tools" / "toolkit" / "toolkit.md").read_text(encoding="utf-8")


def data_sample(seed: list[dict], records: list[dict]) -> str:
    lines = [f"- {r.get('collection') or app_spec.MAIN}: {json.dumps(r.get('values') or {}, ensure_ascii=False)}"
             for r in records[:SEED_IN_SCREEN_PROMPT]]
    lines += [f"- {s['collection']}: {json.dumps(s['values'], ensure_ascii=False)}"
              for s in seed[:SEED_IN_SCREEN_PROMPT]]
    return "\n".join(lines) if lines else "없음"
