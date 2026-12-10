"""Shared fixtures for every test folder. See docs/impl/00-ground-rules.md section 9.

Imports of life modules happen inside the fixtures so that this file can always be loaded.
"""

from __future__ import annotations

import os
import socket

import pytest

# Fixtures shared by more than one domain's tests (pages and API, the pipeline, the collector).
pytest_plugins = ["tests.support.web", "tests.support.pipeline", "tests.support.collect"]

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True, scope="session")
def _every_domain_loaded():
    """As in the real process (life.boot.create_app): every domain has registered what it offers (its
    app and report, its actions, its sections of 설정) before anything runs. Importing them reads no
    data home."""
    try:
        from life import boot

        boot.load()
    except Exception:  # noqa: BLE001 - a broken import is for the tests of that module to show
        pass


@pytest.fixture(autouse=True)
def _scratch_home(tmp_path_factory, monkeypatch):
    """No test may read or write the real data home: LIFE_HOME points at a temporary folder
    unless the test sets its own."""
    monkeypatch.setenv("LIFE_HOME", str(tmp_path_factory.mktemp("default-home")))


@pytest.fixture(autouse=True)
def _classify_off(request, monkeypatch):
    """The grade pass (pipeline/classify.py) runs at the end of match_all. Tests about judging
    count the judge's calls and stops only, so the pass is off unless a test asks for
    `classify_on`."""
    if "classify_on" in request.fixturenames:
        return
    try:
        from life.apps.benefits.pipeline import classify
    except Exception:  # noqa: BLE001 - a broken import is for the tests of that module to show
        return
    monkeypatch.setattr(classify, "classify_shown", lambda *args, **kwargs: 0)


@pytest.fixture
def classify_on():
    """Keep the grade pass running inside match_all."""
    return True


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Tests must not reach the network. Loopback stays open (asyncio needs it on Windows)."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _host(address):
        return address[0] if isinstance(address, tuple) else address

    def connect(self, address, *args, **kwargs):
        if _host(address) in _LOOPBACK:
            return real_connect(self, address, *args, **kwargs)
        raise RuntimeError(f"network access is not allowed in tests: {address!r}")

    def connect_ex(self, address, *args, **kwargs):
        if _host(address) in _LOOPBACK:
            return real_connect_ex(self, address, *args, **kwargs)
        raise RuntimeError(f"network access is not allowed in tests: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)


@pytest.fixture
def life_home(tmp_path, monkeypatch):
    """A temporary, initialized LIFE_HOME. LLM calls go to the fake provider."""
    for name in list(os.environ):
        if name.startswith("LIFE_"):
            monkeypatch.delenv(name)
    root = tmp_path / "life-home"
    monkeypatch.setenv("LIFE_HOME", str(root))
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "fake")
    monkeypatch.setenv("LIFE_DISABLE_WORKER", "1")

    from life.core.db import conn

    conn.init_all()
    return root


@pytest.fixture
def policy_conn(life_home):
    from life.core.db import conn

    connection = conn.connect_policy()
    yield connection
    connection.close()


@pytest.fixture
def me_conn(life_home):
    from life.core.db import conn

    connection = conn.connect_me()
    yield connection
    connection.close()


def _sample_value(field):
    return {"bool": True, "year": 1990, "int": 1, "money": 1000000, "date": "2020-03-02",
            "month": "2027-04", "text": "메모", "yearlist": [2020], "intlist": [1]}.get(
        field.type, field.options[0] if field.type == "choice" and field.options
        else [field.options[0]] if field.type == "multichoice" and field.options else None)


def fill_enough(me_conn, **values):
    """Fill the member's own profile past the 30% from which benefits are searched (DESIGN 4
    "가족"), keeping the given values."""
    from life.core.profile import repo as profile_repo
    from life.core.profile import fields

    chosen = dict(values)
    profile = {**profile_repo.get_profile(me_conn), **chosen}
    for f in fields.PERSONAL_FIELDS:
        if fields.completeness(profile)["enough"]:
            break
        if f.key in profile:
            continue
        try:
            value = fields.validate_value(f.key, _sample_value(f))
        except ValueError:
            continue
        if value is not None:
            chosen[f.key] = profile[f.key] = value
    profile_repo.set_profile_values(me_conn, chosen)
    assert fields.completeness(profile_repo.get_profile(me_conn))["enough"]
    return chosen


@pytest.fixture
def enough_profile(me_conn):
    """The owner's profile filled past 30%."""
    return fill_enough(me_conn)


@pytest.fixture
def fill_profile():
    """fill_enough, for a test that also gives some values of its own."""
    return fill_enough


@pytest.fixture
def fake_provider():
    from life.core.llm.fake import FakeProvider

    return FakeProvider()
