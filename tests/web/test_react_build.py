"""The committed React build (src/life/core/web/static/life-react.js) is built from the sources as
they are: its first line names their hash (vite.config.ts computes it the same way)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "src" / "life" / "core" / "web" / "static" / "life-react.js"


def sources_hash() -> str:
    files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "life").rglob("*")
                   if p.suffix in (".ts", ".tsx") and p.is_file()
                   and not {"__pycache__", "node_modules"} & set(p.parts))
    files.append("package.json")
    h = hashlib.sha256()
    for name in files:
        h.update((name + "\n").encode())
        h.update((ROOT / name).read_text(encoding="utf-8").replace("\r", "").encode())
        h.update(b"\n")
    return h.hexdigest()


def test_the_build_is_from_the_sources_as_they_are():
    first = BUILD.read_text(encoding="utf-8").split("\n", 1)[0]
    m = re.fullmatch(r"/\* life-react sources ([0-9a-f]{64}) \*/", first)
    assert m, "life-react.js has no sources line: npm run build"
    assert m.group(1) == sources_hash(), "the React sources changed since the build: npm run build"


def test_every_page_file_registers_its_page():
    for path in (ROOT / "src" / "life").rglob("*.page.tsx"):
        text = path.read_text(encoding="utf-8")
        assert re.search(r'definePage\("[a-z_]+", ', text), path
