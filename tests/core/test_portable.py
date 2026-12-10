"""A life home can move to another folder or machine: nothing stored in it names where it is
(docs/HOMESERVER.md, rule 1: all state in the life home). Files are kept relative to the home
(attachments, the collected documents' raw and text files); the databases and the settings hold
no path of this machine."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from tests.support.web import XLIFE, RenderingClient

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def naming(home: Path, needles: tuple[str, ...]) -> list[str]:
    """Where under `home` a stored value holds one of `needles`: database cells and text files."""
    found = []
    for path in sorted(home.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix == ".db":
            db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    for col in [r[1] for r in db.execute(f"PRAGMA table_info('{table}')")]:
                        for (value,) in db.execute(f'SELECT "{col}" FROM "{table}"'):
                            if isinstance(value, str) and any(n in value for n in needles):
                                found.append(f"{path.name}:{table}.{col}")
            finally:
                db.close()
        elif path.suffix in (".json", ".toml", ".txt", ".md"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(n in text for n in needles):
                found.append(path.name)
    return found


def test_a_home_moved_to_another_folder_keeps_working(client, life_home, password_set, monkeypatch, tmp_path):
    from life.boot import create_app
    from life.core import config

    r = client.post("/api/chat/files", headers=XLIFE, data={"message": "영수증 넣어줘"},
                    files=[("files", ("영수증.jpg", JPEG, "image/jpeg")),
                           ("files", ("메모.txt", "점심 12,000원".encode(), "text/plain"))])
    assert r.status_code == 200, r.text
    turn_id = r.json()["id"]
    (config.home() / "life.toml").write_text('gant_url = "http://127.0.0.1:8035"\n', encoding="utf-8")

    home = Path(life_home)
    assert not naming(home, (str(home), home.as_posix(), str(home.resolve())))

    moved = tmp_path / "another-machine" / "life"
    shutil.copytree(home, moved)
    monkeypatch.setenv("LIFE_HOME", str(moved))
    with RenderingClient(create_app()) as there:
        assert there.post("/login", data={"password": password_set}, follow_redirects=False).status_code == 303
        photo = there.get(f"/api/chat/{turn_id}/files/0")
        assert photo.status_code == 200 and photo.content == JPEG
        assert there.get(f"/api/chat/{turn_id}/files/1").content == "점심 12,000원".encode()
        assert config.data_path("uploads").resolve().is_relative_to(moved.resolve())
