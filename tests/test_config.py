from __future__ import annotations

import re
from pathlib import Path

import pytest

from life.core import config


def test_paths_under_life_home(life_home):
    assert config.home() == life_home
    assert config.data_dir() == life_home / "data" and config.data_dir().is_dir()
    assert config.raw_dir() == life_home / "data" / "raw" and config.raw_dir().is_dir()
    assert config.text_dir() == life_home / "data" / "text" and config.text_dir().is_dir()
    assert config.work_dir() == life_home / "work" and config.work_dir().is_dir()
    assert config.logs_dir() == life_home / "logs" and config.logs_dir().is_dir()
    assert config.secrets_dir() == life_home / "secrets" and config.secrets_dir().is_dir()
    assert config.policy_db_path() == life_home / "data" / "policy.db"
    assert config.me_db_path() == life_home / "data" / "me.db"
    assert config.policy_db_path().is_file() and config.me_db_path().is_file()
    assert config.data_path("raw/a/b.html") == life_home / "data" / "raw" / "a" / "b.html"


def test_home_fallbacks(monkeypatch, tmp_path):
    monkeypatch.setenv("LIFE_HOME", str(tmp_path / "custom"))
    assert config.home() == tmp_path / "custom"
    monkeypatch.delenv("LIFE_HOME")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # never used: AppData is virtualized per app
    assert config.home() == Path.home() / ".life"


def test_clock_helpers():
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", config.now_iso())
    assert config.today_local().year >= 2026


def test_settings_defaults(life_home):
    s = config.settings()
    assert s.port == 8054 and s.llm_provider == "fake"  # fixture sets the env var
    assert s.public_url is None and s.fetch_delay_sec == 2.0


def test_settings_precedence(life_home, monkeypatch):
    monkeypatch.delenv("LIFE_LLM_PROVIDER")
    assert config.settings().llm_provider == "codex"  # default
    (life_home / "life.toml").write_text('port = 9000\nllm_provider = "fake"\nfetch_delay_sec = 0.5\n',
                                         encoding="utf-8")
    s = config.settings()
    assert (s.port, s.llm_provider, s.fetch_delay_sec) == (9000, "fake", 0.5)
    monkeypatch.setenv("LIFE_PORT", "9100")
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
    s = config.settings()
    assert s.port == 9100 and s.public_url == "https://life.example.com"  # env beats file
    assert s.llm_provider == "fake"  # file beats default


def test_settings_toml_with_bom(life_home):
    (life_home / "life.toml").write_bytes('﻿port = 9001\n'.encode("utf-8"))
    assert config.settings().port == 9001


def test_settings_invalid_value(life_home, monkeypatch):
    monkeypatch.setenv("LIFE_PORT", "abc")
    with pytest.raises(ValueError, match="port"):
        config.settings()
    monkeypatch.delenv("LIFE_PORT")
    (life_home / "life.toml").write_text('port = "abc"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="port"):
        config.settings()


def test_settings_unknown_key(life_home):
    (life_home / "life.toml").write_text('nonsense = 1\n', encoding="utf-8")
    with pytest.raises(ValueError, match="nonsense"):
        config.settings()


def test_setup_logging_idempotent(life_home):
    config.setup_logging()
    config.setup_logging()
    assert (life_home / "logs" / "life.log").exists()
