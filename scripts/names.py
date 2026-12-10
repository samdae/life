"""A rough check for names used but never bound in a module (a missing import after moving code).

    python scripts/names.py            every file under src/life and tests
    python scripts/names.py src/life/core/push.py ...
    python scripts/names.py --unused   also list imports nothing in the file uses
                                       (a line with `# noqa` is left out: a name kept for others to import)

It knows nothing of scopes: a name counts as bound if anything in the file binds it. Good enough to
catch `json.loads` in a file that no longer imports json.
"""
from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def unbound(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bound = set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                if arg is not None:
                    bound.add(arg.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound.update(node.names)
        elif isinstance(node, ast.MatchAs) and node.name:
            bound.add(node.name)
    return sorted({(n.lineno, n.id) for n in ast.walk(tree)
                   if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound})


def unused_imports(path: Path) -> list[tuple[int, str]]:
    """Imported names that nothing in the file reads (not in __init__.py, where imports are the point)."""
    if path.name == "__init__.py":
        return []
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    tree = ast.parse(text)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    exported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            exported |= {e.value for e in getattr(node.value, "elts", []) if isinstance(e, ast.Constant)}
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if any("noqa" in lines[i] for i in range(node.lineno - 1, (node.end_lineno or node.lineno))):
            continue
        for alias in node.names:
            name = (alias.asname or alias.name).split(".")[0]
            if name != "*" and name not in used and name not in exported:
                out.append((node.lineno, name))
    return sorted(out)


def main(argv: list[str]) -> int:
    want_unused = "--unused" in argv
    argv = [a for a in argv if a != "--unused"]
    files = [Path(a) for a in argv] or sorted((ROOT / "src" / "life").rglob("*.py")) + sorted((ROOT / "tests").rglob("*.py"))
    bad = spare = 0
    for path in files:
        shown = path.relative_to(ROOT) if path.is_absolute() else path
        for line, name in unbound(path):
            bad += 1
            print(f"{shown}:{line}: {name}")
        if want_unused:
            for line, name in unused_imports(path):
                spare += 1
                print(f"{shown}:{line}: unused import {name}")
    print(f"{bad} unbound name(s)" + (f", {spare} unused import(s)" if want_unused else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
