"""Backing up a life home and putting it back (`life backup`, `life restore`): one zip with everything
life keeps, so the home can move to another machine. docs/impl/10-core.md section 12, docs/HOMESERVER.md

What goes in: everything under the home except what a machine makes again (`venv/`, `logs/`,
`work/`, caches) and the old copies people leave (`*.bak*`). The databases are copied with SQLite's
online backup, so a running server is no reason to stop: the copy is one consistent moment of each
file. The zip holds `manifest.json`: the format, when, from which version of the code, each file's
size and SHA-256, and each database's schema version.

A restore goes into an empty home (`--force` to put the backup over a home that has data: what it
replaces is moved aside first, into `<home>/before-restore-<stamp>/`). Nothing is written before
every file's hash and every database's integrity is checked, and a database newer than this code
(a schema version it does not know) is refused."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from life.core import config
from life.core.db import conn as db_conn

FORMAT = 1
MANIFEST = "manifest.json"
# Under the home: what a machine makes again, and what must not travel inside a backup.
SKIP_DIRS = {"venv", ".venv", "logs", "work", "__pycache__", "node_modules", "backups"}
SKIP_SUFFIXES = (".db-wal", ".db-shm", ".db-journal", ".lock", ".pyc", ".tmp")
CHUNK = 1 << 20


class BackupError(Exception):
    """A backup that cannot be made or put back, in words for the member."""


def _skipped(rel: PurePosixPath) -> bool:
    if any(part in SKIP_DIRS or part.startswith("before-restore-") for part in rel.parts[:-1]):
        return True
    name = rel.name
    return ".bak" in name or name.endswith(SKIP_SUFFIXES)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _code_version() -> str | None:
    """The commit this code is (git describe), or None outside a checkout."""
    root = Path(__file__).resolve().parents[3]
    try:
        out = subprocess.run(["git", "-C", str(root), "describe", "--always", "--dirty"], capture_output=True,
                             text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _schema_version(path: Path) -> int:
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return int(db.execute("PRAGMA user_version").fetchone()[0])
    finally:
        db.close()


def _copy_database(source: Path, target: Path) -> None:
    """A consistent copy of a database that may be in use (SQLite online backup)."""
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def known_versions() -> dict[str, int]:
    """The newest schema version this code makes, per kind of database."""
    return {name: max(steps) if steps else 1 for name, steps in
            {k: db_conn.MIGRATIONS.get(k, {}) for k in ("policy", "me", "member")}.items()}


def _kind_of(rel: PurePosixPath) -> str | None:
    """'policy', 'me' or 'member' for the databases life opens; None for any other file."""
    if rel == PurePosixPath("data/policy.db"):
        return "policy"
    if rel == PurePosixPath("data/me.db"):
        return "me"
    if rel.parent == PurePosixPath("data/members") and rel.suffix == ".db" and rel.stem.isdigit():
        return "member"
    return None


def make(target: Path, *, home: Path | None = None) -> dict:
    """Write a backup of `home` (the life home) to the zip `target`; returns its manifest."""
    home = Path(home or config.home())
    if not (home / "data" / "me.db").is_file():
        raise BackupError(f"{home}에는 life 데이터가 없어요.")
    target = Path(target)
    if target.exists():
        raise BackupError(f"{target} 파일이 이미 있어요. 다른 이름을 주세요.")
    if target.resolve().is_relative_to(home.resolve()) and not _skipped(
            PurePosixPath(target.resolve().relative_to(home.resolve()).as_posix())):
        raise BackupError("백업 파일은 life 홈 밖이나 홈의 backups 폴더에 두세요.")
    files, databases = [], {}
    with tempfile.TemporaryDirectory(prefix="life-backup-") as scratch:
        scratch_dir = Path(scratch)
        part = target.with_name(target.name + ".part")
        with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            for path in sorted(home.rglob("*")):
                rel = PurePosixPath(path.relative_to(home).as_posix())
                if not path.is_file() or path.is_symlink() or _skipped(rel):
                    continue
                source = path
                if path.suffix == ".db":
                    source = scratch_dir / f"{len(files)}.db"
                    _copy_database(path, source)
                    databases[str(rel)] = _schema_version(source)
                files.append({"path": str(rel), "size": source.stat().st_size, "sha256": _sha256(source)})
                zf.write(source, str(rel))
                if source is not path:
                    source.unlink()
            manifest = {"format": FORMAT, "created_at": config.now_iso(), "code": _code_version(),
                        "databases": databases, "files": files}
            zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
        part.replace(target)
    return manifest


def _read_manifest(zf: zipfile.ZipFile) -> dict:
    try:
        manifest = json.loads(zf.read(MANIFEST).decode("utf-8"))
    except KeyError:
        raise BackupError("life 백업 파일이 아니에요(manifest.json이 없어요).") from None
    if manifest.get("format") != FORMAT:
        raise BackupError(f"이 코드가 모르는 백업 형식이에요({manifest.get('format')}).")
    return manifest


def _has_data(home: Path) -> bool:
    return (home / "data" / "me.db").is_file() or (home / "data" / "policy.db").is_file()


def restore(source: Path, *, home: Path | None = None, force: bool = False) -> dict:
    """Put the backup `source` into `home` (the life home). Checks everything before writing."""
    home = Path(home or config.home())
    source = Path(source)
    if not source.is_file():
        raise BackupError(f"{source} 파일이 없어요.")
    if _has_data(home) and not force:
        raise BackupError(f"{home}에 이미 life 데이터가 있어요. 빈 홈에 풀거나, 덮어쓰려면 --force를 주세요"
                          " (지금 것은 홈 안의 before-restore-<때> 폴더로 옮겨요).")
    home.mkdir(parents=True, exist_ok=True)
    known = known_versions()
    with zipfile.ZipFile(source) as zf:
        manifest = _read_manifest(zf)
        listed = {f["path"]: f for f in manifest["files"]}
        for rel in listed:
            p = PurePosixPath(rel)
            if p.is_absolute() or ".." in p.parts or rel == MANIFEST or ":" in rel:
                raise BackupError(f"백업 안의 경로가 이상해요: {rel}")
        tops = sorted({PurePosixPath(rel).parts[0] for rel in listed})
        for top in tops:
            there = home / top
            if not there.exists() or force:
                continue
            if there.is_dir() and not any(there.rglob("*")):
                there.rmdir()  # an empty folder a fresh setup made
                continue
            raise BackupError(f"{there}이(가) 이미 있어요. 빈 홈에 풀거나 --force를 주세요.")
        staging = Path(tempfile.mkdtemp(prefix="restore-", dir=home))
        try:
            for rel, entry in listed.items():
                out = staging / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(rel) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
                if _sha256(out) != entry["sha256"]:
                    raise BackupError(f"백업 안의 {rel}이(가) 망가졌어요(해시가 달라요).")
                kind = _kind_of(PurePosixPath(rel))
                if out.suffix == ".db":
                    db = sqlite3.connect(f"file:{out.as_posix()}?mode=ro", uri=True)
                    try:
                        ok = db.execute("PRAGMA integrity_check").fetchone()[0]
                        version = int(db.execute("PRAGMA user_version").fetchone()[0])
                    finally:
                        db.close()
                    if ok != "ok":
                        raise BackupError(f"백업 안의 {rel} 데이터베이스가 온전하지 않아요.")
                    if kind and version > known[kind]:
                        raise BackupError(f"{rel}은(는) 이 코드보다 새 버전이에요(v{version}). 코드를 먼저 새로 받으세요.")
            moved_aside = None
            if force and any((home / top).exists() for top in tops):
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                moved_aside = home / f"before-restore-{stamp}"
                moved_aside.mkdir()
                for top in tops:
                    if (home / top).exists():
                        shutil.move(str(home / top), str(moved_aside / top))
            for top in tops:
                shutil.move(str(staging / top), str(home / top))
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return {**manifest, "moved_aside": str(moved_aside) if moved_aside else None, "home": str(home)}


def _size(n: int) -> str:
    return f"{n / (1 << 20):.1f}MB" if n >= 1 << 20 else f"{n / 1024:.0f}KB"


def cmd_backup(args: argparse.Namespace) -> int:
    try:
        manifest = make(Path(args.file))
    except BackupError as e:
        print(str(e))
        return 1
    total = sum(f["size"] for f in manifest["files"])
    print(f"백업했어요: {args.file} (파일 {len(manifest['files'])}개, {_size(total)}, 데이터베이스 "
          f"{len(manifest['databases'])}개)")
    print("이 파일에는 비밀 값(로그인 키, 앱 계정)도 들어 있어요. 안전한 곳에 두세요.")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    try:
        done = restore(Path(args.file), home=Path(args.home) if args.home else None, force=args.force)
    except BackupError as e:
        print(str(e))
        return 1
    print(f"되살렸어요: {done['home']} (파일 {len(done['files'])}개, {done['created_at']}에 만든 백업)")
    if done["moved_aside"]:
        print(f"있던 것은 {done['moved_aside']}에 옮겨 두었어요.")
    print("서버를 다시 켜고, 이 기계에서 Codex·Claude·Gemini 로그인을 다시 하세요 (docs/HOMESERVER.md).")
    return 0


def register(sub) -> None:
    p = sub.add_parser("backup", help="life 홈 전체를 zip 하나로 백업합니다 (서버가 돌아도 됩니다)")
    p.add_argument("file", help="만들 zip 파일 (life 홈 밖)")
    p.set_defaults(func=cmd_backup)
    r = sub.add_parser("restore", help="백업 zip을 life 홈에 되살립니다")
    r.add_argument("file", help="백업 zip 파일")
    r.add_argument("--home", help="되살릴 홈 (기본: LIFE_HOME 또는 ~/.life)")
    r.add_argument("--force", action="store_true", help="데이터가 있는 홈에도 풉니다 (있던 것은 옆으로 옮김)")
    r.set_defaults(func=cmd_restore)
