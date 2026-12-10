"""life backup / life restore (life.core.backup): a home goes into one zip and comes back whole in
another, empty home; a backup is checked before anything is written. docs/impl/10-core.md section 12."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from tests.support.web import XLIFE, RenderingClient

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _fill(home: Path) -> None:
    """What a home has besides its databases: settings, a secret, an app's folder, leftovers."""
    (home / "life.toml").write_text('gant_url = "http://127.0.0.1:8035"\n', encoding="utf-8")
    (home / "secrets").mkdir(exist_ok=True)
    (home / "secrets" / "app-1.json").write_text('{"token": "x"}', encoding="utf-8")
    (home / "apps" / "1" / "src").mkdir(parents=True)
    (home / "apps" / "1" / "src" / "app.py").write_text("def run(ctx):\n    return 1\n", encoding="utf-8")
    (home / "apps" / "1" / "logs").mkdir()
    (home / "apps" / "1" / "logs" / "run.log").write_text("noise", encoding="utf-8")
    for leftover in ("venv/x.txt", "logs/life.log", "work/tmp.txt", "data/me.db.before-v3.bak", "llm.lock"):
        (home / leftover).parent.mkdir(parents=True, exist_ok=True)
        (home / leftover).write_text("leftover", encoding="utf-8")


def test_a_backup_comes_back_whole_in_another_home(client, life_home, me_conn, password_set, monkeypatch, tmp_path):
    from life.boot import create_app
    from life.core import backup
    from life.core import config

    r = client.post("/api/chat/files", headers=XLIFE, data={"message": "영수증"},
                    files=[("files", ("영수증.jpg", JPEG, "image/jpeg"))])
    turn_id = r.json()["id"]
    home = Path(life_home)
    _fill(home)

    zip_path = tmp_path / "life-backup.zip"
    manifest = backup.make(zip_path)  # the server's connections are open: the online backup copes
    names = {f["path"] for f in manifest["files"]}
    assert {"data/me.db", "data/policy.db", "data/members/1.db", "life.toml", "secrets/app-1.json",
            "apps/1/src/app.py"} <= names
    assert not {n for n in names if n.startswith(("venv/", "logs/", "work/")) or ".bak" in n or n.endswith(".lock")}
    assert "apps/1/logs/run.log" not in names
    assert manifest["databases"]["data/me.db"] == backup.known_versions()["me"]
    with zipfile.ZipFile(zip_path) as zf:
        assert json.loads(zf.read("manifest.json"))["format"] == backup.FORMAT

    other = tmp_path / "new-machine" / ".life"
    done = backup.restore(zip_path, home=other)
    assert done["moved_aside"] is None and (other / "apps" / "1" / "src" / "app.py").is_file()
    assert (other / "life.toml").read_text(encoding="utf-8") == (home / "life.toml").read_text(encoding="utf-8")

    monkeypatch.setenv("LIFE_HOME", str(other))
    with RenderingClient(create_app()) as there:
        assert there.post("/login", data={"password": password_set}, follow_redirects=False).status_code == 303
        assert there.get(f"/api/chat/{turn_id}/files/0").content == JPEG
        assert "영수증" in there.get("/chat").text
    assert config.home() == other


def test_a_restore_does_not_write_over_a_home_unless_forced(life_home, tmp_path):
    from life.core import backup

    (life_home / "life.toml").write_text("# then\n", encoding="utf-8")
    zip_path = tmp_path / "b.zip"
    backup.make(zip_path)
    (life_home / "life.toml").write_text("# now\n", encoding="utf-8")
    with pytest.raises(backup.BackupError, match="이미 life 데이터가 있어요"):
        backup.restore(zip_path)
    done = backup.restore(zip_path, force=True)
    aside = Path(done["moved_aside"])  # what the backup replaced, kept
    assert aside.parent == life_home and (aside / "data" / "me.db").is_file()
    assert (aside / "life.toml").read_text(encoding="utf-8") == "# now\n"
    assert (life_home / "life.toml").read_text(encoding="utf-8") == "# then\n"
    with pytest.raises(backup.BackupError, match="이미 있어요"):
        backup.make(zip_path)
    later = tmp_path / "later.zip"
    names = {f["path"] for f in backup.make(later)["files"]}
    assert not [n for n in names if n.startswith("before-restore-")]  # the old copy does not travel


def test_a_broken_or_newer_backup_writes_nothing(life_home, tmp_path):
    from life.core import backup

    good = tmp_path / "good.zip"
    backup.make(good)

    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(broken, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            dst.writestr(item, data + b"x" if item.filename == "data/me.db" else data)
    target = tmp_path / "empty-home"
    with pytest.raises(backup.BackupError, match="망가졌어요"):
        backup.restore(broken, home=target)
    assert not (target / "data").exists() and not [p for p in target.iterdir() if p.name.startswith("restore-")]

    newer = tmp_path / "newer.zip"
    scratch = tmp_path / "newer-db"
    scratch.mkdir()
    with zipfile.ZipFile(good) as src:
        src.extract("data/me.db", scratch)
        manifest = json.loads(src.read("manifest.json"))
    db = sqlite3.connect(scratch / "data" / "me.db")
    db.execute(f"PRAGMA user_version={backup.known_versions()['me'] + 1}")
    db.commit()
    db.close()
    for entry in manifest["files"]:
        if entry["path"] == "data/me.db":
            entry["sha256"] = backup._sha256(scratch / "data" / "me.db")
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(newer, "w") as dst:
        for item in src.infolist():
            if item.filename == "data/me.db":
                dst.write(scratch / "data" / "me.db", "data/me.db")
            elif item.filename == "manifest.json":
                dst.writestr("manifest.json", json.dumps(manifest))
            else:
                dst.writestr(item, src.read(item.filename))
    with pytest.raises(backup.BackupError, match="새 버전"):
        backup.restore(newer, home=target)
    assert not (target / "data").exists()


def test_the_commands_say_what_they_did(life_home, tmp_path, capsys):
    from life import cli

    zip_path = tmp_path / "c.zip"
    assert cli.main(["backup", str(zip_path)]) == 0
    out = capsys.readouterr().out
    assert "백업했어요" in out and "비밀 값" in out
    assert cli.main(["restore", str(zip_path)]) == 1
    assert "--force" in capsys.readouterr().out
    assert cli.main(["restore", str(zip_path), "--home", str(tmp_path / "h")]) == 0
    assert "되살렸어요" in capsys.readouterr().out
