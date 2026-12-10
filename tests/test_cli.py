from __future__ import annotations

import pytest

from life import cli
from life.core.db import conn as db_conn
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import runs as runs_repo
from life.apps.benefits.repo import policy as policy_repo


def test_init_creates_everything(tmp_path, monkeypatch, capsys):
    root = tmp_path / "fresh-home"
    monkeypatch.setenv("LIFE_HOME", str(root))
    assert cli.main(["init"]) == 0
    out = capsys.readouterr().out
    assert str(root / "data" / "policy.db") in out and str(root / "data" / "me.db") in out
    for rel in ("data/raw", "data/text", "work", "logs", "secrets", "data/policy.db", "data/me.db"):
        assert (root / rel).exists()
    assert cli.main(["init"]) == 0  # idempotent


def test_status_empty_and_filled(life_home, capsys):
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "출처: 0개" in out and "답을 기다리는 질문: 0개" in out and "최근 실행: 없음" in out

    p = db_conn.connect_policy()
    sid = policy_repo.upsert_source(p, key="k", name="n", domain="tax", kind="page", url="u")
    doc = policy_repo.insert_document(p, source_id=sid, url="u", title="t", format="html",
                                      content_hash="h", raw_path="r")
    policy_repo.replace_sections(p, doc, [{"seq": 1, "heading": None, "text_path": "t", "text_chars": 1}])
    p.close()
    m = db_conn.connect_me()
    benefit_repo.open_question(m, text="질문")
    run = runs_repo.start_run(m, "daily")
    runs_repo.finish_run(m, run, status="ok")
    m.close()
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "출처: 1개" in out and "fetched 1" in out and "추출 대기 섹션: 1개" in out
    assert "질문: 1개" in out and "daily ok" in out


def test_no_command_prints_help(life_home, capsys):
    assert cli.main([]) == 2
    assert "init" in capsys.readouterr().out


def test_unknown_command_exits(life_home):
    with pytest.raises(SystemExit) as exc:
        cli.main(["nonsense"])
    assert exc.value.code == 2


def test_missing_command_modules_are_skipped(life_home, monkeypatch):
    real = cli.importlib.import_module

    def fake_import(name, *a, **k):
        if name == "life.apps.benefits.collect.cli":
            raise ImportError("not here")
        return real(name, *a, **k)

    monkeypatch.setattr(cli.importlib, "import_module", fake_import)
    assert cli.main(["init"]) == 0


def test_registered_module_is_called(life_home, monkeypatch):
    import types

    mod = types.ModuleType("life.apps.benefits.collect.cli")

    def register(sub):
        p = sub.add_parser("hello")
        p.set_defaults(func=lambda args: 7)

    mod.register = register
    real = cli.importlib.import_module
    monkeypatch.setattr(cli.importlib, "import_module",
                        lambda name, *a, **k: mod if name == "life.apps.benefits.collect.cli" else real(name, *a, **k))
    assert cli.main(["hello"]) == 7
