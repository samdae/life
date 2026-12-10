"""Version 6 of me.db: the family (DESIGN 4 "가족", docs/impl/10-core.md 2.1). A version 5 database with
one owner becomes the family database plus the owner's own file, losing nothing."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from life.core import config
from life.core.db import conn as db_conn
from life.core import family as family_repo
from life.core.db import kv
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.core import push


def _v5_database() -> None:
    path = config.me_db_path()
    for p in (path, config.member_db_path(db_conn.OWNER_ID)):
        for suffix in ("", "-wal", "-shm"):
            Path(str(p) + suffix).unlink(missing_ok=True)
    v5 = sqlite3.connect(str(path))
    v5.executescript((Path(db_conn.__file__).parent / "schema_me.sql").read_text(encoding="utf-8"))
    v5.execute("PRAGMA user_version=1")
    v5.executescript(db_conn._ME_2)
    for script in (db_conn._ME_3, db_conn._ME_4, db_conn._ME_5):
        v5.executescript(script)
    rows = [("region_sido", "서울특별시"), ("household_size", 2), ("birth_year", 1990),
            ("employment_types", ["정규직 근로자"])]
    v5.executemany("INSERT INTO profile (key, value_json, source, updated_at) VALUES (?, ?, 'user', 't')",
                   [(k, json.dumps(v, ensure_ascii=False)) for k, v in rows])
    v5.executemany("INSERT INTO kv (k, v) VALUES (?, ?)",
                   [("password", "scrypt$c2FsdA==$aGFzaA=="), ("password_short", "1"), ("theme", "dark"),
                    ("home_screen", "briefing")])
    v5.execute("INSERT INTO item_states (item_id, state, updated_at) VALUES (7, 'done', 't')")
    v5.execute("INSERT INTO questions (text, created_at) VALUES ('이사 계획이 있나요?', 't')")
    v5.execute("INSERT INTO chat_turns (message, created_at) VALUES ('안녕', 't')")
    v5.execute("INSERT INTO push_subscriptions (endpoint, p256dh, auth, created_at) VALUES ('https://p/1', 'a', 'b', 't')")
    v5.execute("INSERT INTO apps (name, icon, spec_json, created_at, updated_at) VALUES ('결혼 준비', '💍', '{}', 't', 't')")
    v5.execute("INSERT INTO app_records (app_id, values_json, created_at, updated_at) VALUES (1, '{}', 't', 't')")
    v5.execute("INSERT INTO runs (job, status, started_at) VALUES ('daily', 'ok', 't')")
    v5.commit()
    v5.close()


def test_version_5_becomes_the_family_and_the_owners_file(life_home):
    _v5_database()
    family = db_conn.connect_family()
    try:
        assert family.execute("PRAGMA user_version").fetchone()[0] == 11
        owner = family_repo.get_member(family, db_conn.OWNER_ID)
        assert owner["role"] == "admin" and owner["name"] == "나" and owner["password_short"]
        assert family_repo.password_hash_of(family, 1) == "scrypt$c2FsdA==$aGFzaA=="
        assert owner["session_epoch"] == 0  # the cookies made before keep working
        household = {r["key"]: json.loads(r["value_json"]) for r in family.execute("SELECT * FROM household")}
        assert household == {"region_sido": "서울특별시", "household_size": 2}
        assert family.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 0
        tables = {r[0] for r in family.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not tables & set(db_conn.PERSONAL_TABLES)
        app = family.execute("SELECT owner_id, shared FROM apps").fetchone()
        assert tuple(app) == (1, 0)
        assert family.execute("SELECT member_id FROM app_records").fetchone()[0] == 1  # only the owner wrote before
        assert family.execute("SELECT member_id FROM chat_turns").fetchone()[0] == 1
        assert family.execute("SELECT member_id FROM push_subscriptions").fetchone()[0] == 1
        assert family.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
    finally:
        family.close()
    me = db_conn.connect_me()
    try:
        assert me.execute("PRAGMA user_version").fetchone()[0] == 2
        own = {r["key"] for r in me.execute("SELECT key FROM main.profile")}
        assert own == {"birth_year", "employment_types"}
        assert profile_repo.get_profile(me) == {"birth_year": 1990, "employment_types": ["정규직 근로자"],
                                           "household_size": 2, "region_sido": "서울특별시"}
        assert kv.get(me, "theme") == "dark" and kv.get(me, "home_screen") == "briefing"
        assert kv.get(me, "password") is None
        assert benefit_repo.get_item_states(me)[7]["state"] == "done"
        assert len(benefit_repo.list_questions(me)) == 1
        assert [a["name"] for a in app_repo.list_apps(me)] == ["결혼 준비"]
        assert len(chat_repo.list_chat_turns(me)) == 1 and len(push.list_subscriptions(me)) == 1
    finally:
        me.close()


def test_migration_runs_once(life_home):
    _v5_database()
    db_conn.connect_family().close()
    me = db_conn.connect_me()
    profile_repo.set_profile_values(me, {"birth_year": 1991})
    me.close()
    db_conn.connect_family().close()  # nothing is moved again
    me = db_conn.connect_me()
    try:
        assert profile_repo.get_profile(me)["birth_year"] == 1991
    finally:
        me.close()


def test_household_keys_go_to_the_family_and_personal_ones_stay(life_home):
    me = db_conn.connect_me()
    try:
        profile_repo.set_profile_values(me, {"region_sido": "경기도", "birth_year": 1990})
        assert me.execute("SELECT COUNT(*) FROM main.profile WHERE key='region_sido'").fetchone()[0] == 0
        row = me.execute("SELECT updated_by FROM household WHERE key='region_sido'").fetchone()
        assert row["updated_by"] == 1
    finally:
        me.close()
