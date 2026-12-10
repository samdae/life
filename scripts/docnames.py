"""Names a chapter mentions that the code does not have.

    python scripts/docnames.py                    every chapter under docs/impl/ (not the old document)
    python scripts/docnames.py docs/impl/12-core-web.md ...

A chapter is kept in step with the code by hand; this finds what slipped. It reads the code spans
of a chapter (`like this`, and fenced blocks) and reports every word in them that occurs nowhere in
src/, tests/, scripts/ or pyproject.toml: a function that was renamed, a file that moved, a setting
that is gone. A word is an identifier with the hyphens and dots inside it (`life-ui.js`,
`registry.reports`); a dotted or hyphenated one is known when the code has it whole or has every
part. A few examples that are not names are reported too: read the list, it is short.
Exit code 1 when anything is reported. docs/impl/00-ground-rules.md
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_DIRS = ("src", "tests", "scripts", "deploy")
CODE_SUFFIXES = {".py", ".js", ".html", ".css", ".sql", ".md", ".json", ".toml", ".txt", ".svg", ".webmanifest",
                 ".ps1", ".cmd", ".bat", ".xml", ".yml"}
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:[-.][A-Za-z0-9_]+)*")
SPAN = re.compile(r"`([^`\n]+)`")
# Of a line in a fenced block, the code: up to a comment, or up to the gap before a description
# ("routes.py     the pages and the API").
CODE_PART = re.compile(r"\s*(.*?)(?=\s(?:#|//)\s|\s{2,}\S|$)")
COMMENT_LINE = re.compile(r"\s*(#|//|--)(\s|$)")    # a line of a fenced block that is only a comment
PLACEHOLDER = re.compile(r"<[^<>=]*>")                 # <member id>, <domain>: what stands for a value
# Words of a code span that are prose or syntax, not names of this code base.
PLAIN = {
    "true", "false", "none", "null", "self", "str", "int", "bool", "dict", "list", "tuple", "float", "bytes",
    "def", "class", "return", "import", "from", "with", "async", "await", "function", "var", "else", "elif",
    "path", "date", "iso", "json", "html", "http", "https", "utf-8", "sha256", "post", "get", "put", "delete",
    "head", "options", "example", "test", "www", "com",
    # words of examples in the chapters (a path on the owner's PC, the parts of a cookie)
    "packages", "localcache", "claude_", "unix", "b64url", "uppercase_name", "_to_text",
}


def words_of(text: str) -> set[str]:
    """Every word of the code, whole and in parts, also in lower case."""
    known: set[str] = set()
    for word in WORD.findall(text):
        known.add(word)
        known.update(pieces(word))
    known.update({w.lower() for w in known})
    return known


def corpus() -> str:
    parts: list[str] = []
    for name in CODE_DIRS:
        for path in (ROOT / name).rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix.lower() not in CODE_SUFFIXES:
                continue
            parts.append(path.relative_to(ROOT).as_posix())
            if path.resolve() == Path(__file__).resolve():
                continue  # its own lists of words would make every one of them known
            try:
                parts.append(path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, OSError):
                continue
    for extra in ("pyproject.toml", "CLAUDE.md"):
        if (ROOT / extra).is_file():
            parts.append(extra)  # the file's own name is a name too
            parts.append((ROOT / extra).read_text(encoding="utf-8"))
    return "\n".join(parts)


def spans(text: str):
    """(line number, code text) for every inline span and every line of a fenced block."""
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            if not COMMENT_LINE.match(line):
                yield number, PLACEHOLDER.sub(" ", CODE_PART.match(line).group(1))
        else:
            for match in SPAN.finditer(line):
                yield number, PLACEHOLDER.sub(" ", match.group(1))


def pieces(word: str) -> list[str]:
    """The word itself and, when it is dotted or hyphenated, what to fall back on: its parts."""
    return [p for p in re.split(r"[.-]", word) if p]


def missing(word: str, known: set[str]) -> bool:
    def unknown(w: str) -> bool:
        return len(w) >= 4 and not w.isdigit() and w.lower() not in PLAIN and w not in known and w.lower() not in known

    if not unknown(word):
        return False
    parts = pieces(word)
    return any(unknown(p) for p in parts) if len(parts) > 1 else True


def check(path: Path, known: set[str]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    for number, span in spans(path.read_text(encoding="utf-8")):
        for word in WORD.findall(span):
            word = word.strip(".-")
            if word in seen:
                continue
            if missing(word, known):
                seen.add(word)
                found.append((number, word))
    return found


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv] or sorted(
        p for p in (ROOT / "docs" / "impl").glob("*.md") if not p.name.startswith("_"))
    known = words_of(corpus())
    total = 0
    for path in files:
        path = path if path.is_absolute() else ROOT / path
        for number, word in check(path, known):
            total += 1
            print(f"{path.relative_to(ROOT).as_posix()}:{number}: {word}")
    print(f"{total} name(s) the code does not have")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
