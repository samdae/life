"""The layers hold: imports go downward only, apps do not know each other, and the assistant sees the
apps only through the registry. docs/impl/00-ground-rules.md.

    assistant   the assistant: briefing, chat, builder, suggest, settings, profile, family
    apps        the things it does: benefits, stocks
    tools       what it works with: ui, appkit, toolkit
    core        the ground: config, db, auth, push, llm, profile, registry, actions, events, report, web

A crossing that has to stay for a while is written down in KNOWN with where it ends. The test fails
for a new crossing, and also when a KNOWN line no longer happens, so the list only gets shorter.
Today there is none. The same rules hold for the templates and for the React sources (ui/*.tsx).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
LIFE = SRC / "life"
LAYERS = {"core": 0, "tools": 1, "apps": 2, "assistant": 3}

# Crossings that exist today: "from -> to" by domain: the reason, and where it ends.
KNOWN: dict[str, str] = {}

# Templates that take a piece from another domain's folder: "from -> to".
KNOWN_TEMPLATES: dict[str, str] = {}


def domain_of(module: str) -> str | None:
    """'life.apps.benefits.views' -> 'apps.benefits'; 'life.core.db.conn' -> 'core'; the assembly
    files at the top (life.boot, life.cli, ...) -> None."""
    parts = module.split(".")
    if len(parts) < 2 or parts[0] != "life" or parts[1] not in LAYERS:
        return None
    if parts[1] == "core":
        return "core"
    return ".".join(parts[1:3]) if len(parts) >= 3 else parts[1]


def against(here: str, there: str) -> bool:
    """Is using `there` from `here` against the rules? Upward is; so is one app using another, and the
    assistant reaching into an app (it asks the registry). Domains of the tools, and of the assistant,
    may use each other."""
    if there in (here, "core"):
        return False
    a, b = LAYERS[here.split(".")[0]], LAYERS[there.split(".")[0]]
    return b > a or (a == b == LAYERS["apps"]) or (a == LAYERS["assistant"] and b == LAYERS["apps"])


def _module_name(path: Path) -> str:
    rel = path.relative_to(SRC).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _is_module(name: str) -> bool:
    path = SRC.joinpath(*name.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def imports_of(path: Path) -> set[str]:
    """Every life module this file imports, anywhere in it (a late import inside a function counts)."""
    module = _module_name(path)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names if alias.name.split(".")[0] == "life")
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = package.split(".")
                up = up[:len(up) - (node.level - 1)]
                base = ".".join(up + ([base] if base else []))
            if base.split(".")[0] != "life":
                continue
            for alias in node.names:
                full = f"{base}.{alias.name}"
                found.add(full if _is_module(full) else base)
    return found


def crossings() -> dict[str, list[str]]:
    """{'from -> to': ['file: module', ...]} for every import against the rules."""
    out: dict[str, list[str]] = {}
    for path in sorted(LIFE.rglob("*.py")):
        here = domain_of(_module_name(path))
        if here is None:
            continue                                    # the assembly may import anything
        for target in sorted(imports_of(path)):
            there = domain_of(target)
            where = f"{path.relative_to(SRC).as_posix()}: {target}"
            if there is None:
                if target != "life":                    # `import life` (the package itself) is fine
                    out.setdefault(f"{here} -> top", []).append(where)
                continue
            if against(here, there):
                out.setdefault(f"{here} -> {there}", []).append(where)
    return out


def test_imports_go_downward_only():
    found = crossings()
    new = {pair: lines for pair, lines in found.items() if pair not in KNOWN}
    assert not new, "imports against the layers (docs/impl/00-ground-rules.md):\n" + "\n".join(
        f"  {pair}\n" + "\n".join(f"    {line}" for line in lines) for pair, lines in sorted(new.items()))


def test_known_crossings_still_exist():
    gone = sorted(set(KNOWN) - set(crossings()))
    assert not gone, f"put right, so take them out of KNOWN in tests/test_layers.py: {gone}"


# --- templates ---------------------------------------------------------------------------------------

_TEMPLATE_REF = re.compile(r"""{%-?\s*(?:extends|include|from|import)\s+["']([^"']+)["']""")


def _template_domains() -> dict[str, str]:
    owners: dict[str, str] = {}
    for path in sorted(LIFE.rglob("templates/*.html")):
        module = ".".join(path.parent.parent.relative_to(SRC).parts)
        owners[path.name] = domain_of(module + ".x") or "core"
    return owners


def template_crossings() -> dict[str, list[str]]:
    owners = _template_domains()
    out: dict[str, list[str]] = {}
    for path in sorted(LIFE.rglob("templates/*.html")):
        here = owners[path.name]
        for name in sorted(set(_TEMPLATE_REF.findall(path.read_text(encoding="utf-8")))):
            there = owners.get(name)
            assert there is not None, f"{path.name} uses {name}, which is in no templates/ folder"
            if against(here, there):
                out.setdefault(f"{here} -> {there}", []).append(f"{path.name}: {name}")
    return out


def test_templates_take_pieces_from_below_only():
    found = template_crossings()
    new = {pair: lines for pair, lines in found.items() if pair not in KNOWN_TEMPLATES}
    assert not new, "templates against the layers:\n" + "\n".join(
        f"  {pair}: {', '.join(lines)}" for pair, lines in sorted(new.items()))
    gone = sorted(set(KNOWN_TEMPLATES) - set(found))
    assert not gone, f"put right, so take them out of KNOWN_TEMPLATES in tests/test_layers.py: {gone}"


# --- React sources (ui/*.tsx, *.ts) -------------------------------------------------------------------

_TS_IMPORT = re.compile(r"""^\s*(?:import|export)\s+(?:[^"';]+?\s+from\s+)?["'](\.[^"']+)["']""", re.M)


def _ts_domain(path: Path) -> str | None:
    """'life/apps/stocks/ui/parts.tsx' -> 'apps.stocks'; life/boot.tsx (the assembly) -> None."""
    rel = path.relative_to(LIFE).with_suffix("")
    return domain_of("life." + ".".join(rel.parts))


def ts_crossings() -> dict[str, list[str]]:
    """{'from -> to': ['file: what', ...]} for every relative import of a React source against the rules."""
    out: dict[str, list[str]] = {}
    for path in sorted(LIFE.rglob("*.ts*")):
        if path.suffix not in (".ts", ".tsx") or "node_modules" in path.parts:
            continue
        here = _ts_domain(path)
        if here is None:
            continue                                    # boot.tsx finds every page and part
        for spec in sorted(set(_TS_IMPORT.findall(path.read_text(encoding="utf-8")))):
            target = (path.parent / spec).resolve()
            where = f"{path.relative_to(SRC).as_posix()}: {spec}"
            if not target.is_relative_to(LIFE.resolve()):
                out.setdefault(f"{here} -> outside", []).append(where)
                continue
            there = _ts_domain(LIFE / target.relative_to(LIFE.resolve()))
            if there is None:
                out.setdefault(f"{here} -> top", []).append(where)
            elif against(here, there):
                out.setdefault(f"{here} -> {there}", []).append(where)
    return out


def test_react_sources_import_downward_only():
    found = ts_crossings()
    assert not found, "React imports against the layers (docs/impl/00-ground-rules.md):\n" + "\n".join(
        f"  {pair}\n" + "\n".join(f"    {line}" for line in lines) for pair, lines in sorted(found.items()))


def test_the_react_import_pattern_sees_every_form():
    text = ('import { a } from "./a";\nimport {\n  b,\n} from "../b";\nimport "./c";\nexport { d } from "./d";\n'
            'import React from "react";')
    assert _TS_IMPORT.findall(text) == ["./a", "../b", "./c", "./d"]
    assert _ts_domain(LIFE / "apps" / "stocks" / "ui" / "parts.tsx") == "apps.stocks"
    assert _ts_domain(LIFE / "core" / "web" / "ui" / "page.tsx") == "core" and _ts_domain(LIFE / "boot.tsx") is None


def test_against():
    assert against("core", "tools.ui") and against("tools.appkit", "apps.benefits")
    assert against("apps.benefits", "assistant.briefing") and against("apps.benefits", "apps.stocks")
    assert against("assistant.chat", "apps.benefits")
    assert not against("apps.benefits", "tools.appkit") and not against("assistant.chat", "tools.appkit")
    assert not against("assistant.chat", "assistant.builder") and not against("tools.appkit", "tools.ui")
    assert not against("apps.benefits", "core") and not against("apps.benefits", "apps.benefits")


def test_domain_of():
    assert domain_of("life.apps.benefits.pipeline.match") == "apps.benefits"
    assert domain_of("life.assistant.chat") == "assistant.chat"
    assert domain_of("life.core.db.conn") == "core" and domain_of("life.core") == "core"
    assert domain_of("life.tools.appkit.store") == "tools.appkit"
    assert domain_of("life.boot") is None and domain_of("life") is None and domain_of("fastapi") is None


def test_the_app_sdk_imports_nothing_of_life():
    """src/life_app runs where life is not (an app's container): no import of life in it, anywhere.
    life's own layers may import it (it is below core)."""
    found = [f"{path.relative_to(SRC).as_posix()}: {target}" for path in sorted((SRC / "life_app").rglob("*.py"))
             for target in sorted(imports_of(path))]
    assert not found, "life_app must not import life:\n" + "\n".join(found)
