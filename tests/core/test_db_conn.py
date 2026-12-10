"""life.core.db.conn: how a connection is set up, and that the databases of the first release are
brought up to date with their rows."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from life.core.db import conn as db_conn


def test_connection_setup(life_home):
    c = db_conn.connect_policy()
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 2
        assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert isinstance(c.execute("SELECT 1 AS x").fetchone(), sqlite3.Row)
    finally:
        c.close()
    db_conn.init_all()  # idempotent
    c = db_conn.connect_family()
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 11
        assert c.member_id is None
    finally:
        c.close()
    c = db_conn.connect_me()  # the first member's file, with the family's attached
    try:
        assert c.member_id == db_conn.OWNER_ID
        assert c.execute("PRAGMA user_version").fetchone()[0] == 2  # member version 2: the assistant's tables
        assert c.execute("PRAGMA family.user_version").fetchone()[0] == 11
    finally:
        c.close()


def test_version_1_databases_are_migrated_and_keep_their_rows(life_home):
    import life.core.config as config

    # a me.db made by the first release, with one verdict in it
    me_path = config.me_db_path()
    for suffix in ("", "-wal", "-shm"):  # the fixture may have made a current one already
        Path(str(me_path) + suffix).unlink(missing_ok=True)
    old = sqlite3.connect(str(me_path))
    old.executescript((Path(db_conn.__file__).parent / "schema_me.sql").read_text(encoding="utf-8"))
    old.execute("PRAGMA user_version=1")
    old.execute("INSERT INTO matches (item_id, item_version, profile_hash, verdict, stage, why, created_at)"
                " VALUES (1, 1, 'h', '해당', 'llm', '이유', '2026-12-01T00:00:00Z')")
    old.commit()
    old.close()
    for suffix in ("", "-wal", "-shm"):  # nor the owner's member file
        Path(str(config.member_db_path(db_conn.OWNER_ID)) + suffix).unlink(missing_ok=True)
    c = db_conn.connect_me()
    try:
        assert c.execute("PRAGMA family.user_version").fetchone()[0] == 11
        assert [tuple(r) for r in c.execute("SELECT verdict, why, tags_json FROM matches")] == [("해당", "이유", None)]
        c.execute("INSERT INTO matches (item_id, item_version, profile_hash, verdict, stage, why, created_at)"
                  " VALUES (2, 1, 'h', '비해당', 'triage', '간단 검토', '2026-12-01T00:00:00Z')")
        assert c.execute("SELECT COUNT(*) FROM triage").fetchone()[0] == 0
        for table in ("chat_turns", "apps", "app_records"):
            assert c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        c.execute("INSERT INTO item_states (item_id, state, until_day, updated_at)"
                  " VALUES (1, 'using', '2027-03-31', '2026-12-08T00:00:00Z')")
        c.execute("INSERT INTO profile (key, value_json, source, updated_at) VALUES ('x', '1', 'chat', 'now')")
    finally:
        c.close()
    p = db_conn.connect_policy()
    try:
        assert p.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0] == 0
        assert p.execute("SELECT COUNT(*) FROM seen_lines").fetchone()[0] == 0
    finally:
        p.close()
