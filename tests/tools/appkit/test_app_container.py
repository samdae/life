"""An app's code in a container (docs/impl/22-tools-appkit.md "Server code", docs/APP_CONTAINER.md): the run
reaches life only through its session of the app API; the container is boxed in; the app SDK stands
alone. Docker itself is stood in for: the container's side (life_app.run with life_app.remote.Ctx)
runs here, calling the API through the test client."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import life
from life.tools.appkit import api as app_api
from life.tools.appkit import code as app_code
from life.tools.appkit import containers
from life.tools.appkit import repo as app_repo
from life.tools.appkit import runner
from life.core.llm.fake import FakeProvider
from life_app import remote
from life_app.run import execute
from tests.tools.appkit.test_code import CODE, watch_spec

ACCOUNT = {"id": "me", "password": "pw"}
MORE = CODE + '''

def peek(ctx, args):
    found = ctx.records("found")
    return {"account": ctx.account("camp")["id"], "ai": ctx.ai("요약", {"n": len(found)}), "found": len(found)}
'''


class ClientApi(remote.Api):
    """life's app API through the test client, as the container would reach it over HTTP."""

    def __init__(self, client, token: str):
        super().__init__("http://testserver", token)
        self.client = client

    def call(self, op, payload=None, *, timeout=None):
        r = self.client.post(app_api.PATH + op, json=payload or {}, headers={"Authorization": f"Bearer {self.token}"})
        answer = r.json()
        if "error" in answer:
            raise (remote.AccountMissing if answer.get("kind") == "account" else remote.ToolkitError)(answer["error"])
        return answer.get("value")


@pytest.fixture
def in_container(client, monkeypatch):
    """Every run goes the container's way; the container is stood in for here."""
    seen = []

    def fake_run(request, *, src, files, state, token, timeout):
        seen.append({"request": request, "src": src, "token": token})
        folder = files.parent
        req = {**request, "code_path": str(src / "app.py"), "folder": str(folder)}
        return execute(req, lambda r: remote.Ctx(app=r["app"], member_id=r["member_id"], folder=folder,
                                                 test=bool(r["test"]), api=ClientApi(client, token)))

    monkeypatch.setattr(containers, "use_container", lambda: True)
    monkeypatch.setattr(containers, "why_not", lambda: None)
    monkeypatch.setattr(containers, "run", fake_run)
    return seen


def _app(me_conn, code=MORE):
    app_id = app_repo.create_app(me_conn, watch_spec(actions=[{"key": "count", "label": "개수"},
                                                              {"key": "peek", "label": "보기"}]), None)
    app_repo.add_record(me_conn, app_id, {"day": "2026-12-24"}, "dates")
    app_code.write_code(app_id, code)
    return app_repo.get_app(me_conn, app_id)


def test_a_container_run_reaches_life_only_through_its_session(in_container, me_conn, monkeypatch):
    pushed = []
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: pushed.append(payload))
    app = _app(me_conn)
    app_code.write_account(1, app["id"], app["spec"]["accounts"][0], ACCOUNT)

    out = runner.run(app, "check", member_id=1)
    assert out["ok"], out
    assert [r["values"]["site"] for r in app_repo.list_records(me_conn, app["id"], "found")] == ["A-2026-12-24"]
    assert [p["title"] for p in pushed] == ["캠핑 빈자리: 자리 났어요"]
    logs = "\n".join(out["logs"])
    assert "new 2" in logs and "알림: 자리 났어요" in logs and "no account" not in logs  # the account was there
    assert in_container[0]["request"]["member_id"] == 1 and "seed" not in in_container[0]["request"]

    monkeypatch.setattr("life.core.llm.provider.get_provider", lambda: FakeProvider({"app_ai": {"result": "한 건"}}))
    peek = runner.run(app, "peek", member_id=1)
    assert peek["ok"], peek
    assert peek["result"] == {"account": "me", "ai": "한 건", "found": 1}
    assert app_api._sessions == {}  # each run's session ended with it
    assert app_api.find(in_container[-1]["token"]) is None


def test_a_test_run_in_a_container_keeps_records_in_life_and_sends_nothing(in_container, life_home, monkeypatch):
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: pytest.fail("a test run pushed"))
    target = {"name": "캠핑 빈자리", "spec": watch_spec()}
    seed = [{"collection": "dates", "values": {"day": "2026-12-24"}}]
    out = runner.run(target, "check", member_id=1, test=True, code=CODE, seed=seed)
    assert out["ok"], out
    assert [n["title"] for n in out["notifications"]] == ["자리 났어요"]
    assert len(out["records"]["found"]) == 1  # what the run wrote, kept by life's side of the session
    assert "no account" in "\n".join(out["logs"])


def test_the_app_api_refuses_what_is_not_its_run(client, me_conn, life_home, monkeypatch):
    app, other = _app(me_conn), _app(me_conn)
    theirs = app_repo.list_records(me_conn, other["id"], "dates")[0]["id"]
    session = app_api.open_session(app, 1, folder=app_code.app_dir(app["id"]), test=False, seed=None, seconds=60)
    bearer = {"Authorization": f"Bearer {session.token}"}

    def call(op, payload, headers=bearer):
        r = client.post(app_api.PATH + op, json=payload, headers=headers)
        return r.status_code, r.json()

    assert call("records.list", {"coll": "dates"}, headers={})[0] == 401
    assert call("records.list", {"coll": "dates"}, headers={"Authorization": "Bearer nope"})[0] == 401
    assert call("records.list", {"coll": "dates"}, headers={**bearer, "Cf-Connecting-Ip": "1.2.3.4"})[0] == 403
    status, body = call("records.list", {"coll": "dates"})
    assert status == 200 and len(body["value"]) == 1
    assert call("records.update", {"id": theirs, "values": {"day": "2027-01-01"}}) == (
        400, {"error": "기록을 찾지 못했어요.", "kind": "toolkit"})
    assert call("records.remove", {"id": theirs})[0] == 400
    assert call("records.add", {"coll": "dates", "values": {"day": "아무거나"}})[0] == 400  # the spec still checks
    assert call("drop.tables", {})[0] == 404
    assert call("account", {"key": "camp"}) == (404, {"error": "'camp' 계정이 아직 없어요. 앱 정보 → 계정에서 넣어 주세요.",
                                                      "kind": "account"})
    monkeypatch.setattr("life.core.llm.provider.get_provider", lambda: FakeProvider({"app_ai": {"result": "ok"}}))
    for _ in range(20):
        assert call("ai", {"task": "t", "text": "x"})[0] == 200
    assert call("ai", {"task": "t", "text": "x"})[0] == 429
    assert len(app_repo.list_records(me_conn, other["id"], "dates")) == 1
    app_api.close_session(session)
    assert call("records.list", {"coll": "dates"})[0] == 401

    test_run = app_api.open_session(app, 1, folder=app_code.app_dir(app["id"]), test=True, seed=[], seconds=60)
    as_test = {"Authorization": f"Bearer {test_run.token}"}
    assert call("notify", {"title": "x"}, headers=as_test)[0] == 400
    assert call("account", {"key": "camp"}, headers=as_test)[1]["kind"] == "account"
    assert call("records.add", {"coll": "dates", "values": {"day": "2026-12-25"}}, headers=as_test)[0] == 200
    assert len(app_repo.list_records(me_conn, app["id"], "dates")) == 1  # a test run writes to memory only
    assert app_api.close_session(test_run) == {"dates": [{"day": "2026-12-25"}]}


def test_the_container_is_boxed_in(life_home, monkeypatch, tmp_path):
    monkeypatch.setenv("LIFE_APP_API", "http://host.docker.internal:8054")
    folder = app_code.app_dir(7)
    line = containers.command("life-app-7-x", src=folder / "src", files=folder / "files", state=folder / "state",
                              token="tok")
    text = " ".join(line)
    for part in ("run --rm -i", "--cap-drop ALL", "--security-opt no-new-privileges", "--memory 1g", "--cpus 1",
                 "--pids-limit 512", "LIFE_API=http://host.docker.internal:8054", "LIFE_RUN_TOKEN=tok",
                 "--add-host host.docker.internal:host-gateway", "-m life_app.run"):
        assert part in text, part
    assert f"{containers.host_path(folder / 'src')}:/app/src:ro" in line and "--network" not in line
    assert not any(a in ("-p", "--publish", "--privileged") for a in line) and "docker.sock" not in text

    monkeypatch.setenv("LIFE_APP_NETWORK", "life_default")
    monkeypatch.setenv("LIFE_HOST_HOME", "/srv/life/.life")
    line = containers.command("n", src=folder / "src", files=folder / "files", state=folder / "state", token="t")
    assert line[line.index("--network") + 1] == "life_default" and "--add-host" not in line
    assert "/srv/life/.life/apps/7/src:/app/src:ro" in line


def test_a_restart_removes_only_this_homes_leftover_containers(life_home, monkeypatch):
    line = containers.command("n", src=life_home / "s", files=life_home / "f", state=life_home / "t", token="t")
    assert f"life.home={containers.home_id()}" in line and f"life.boot={containers.BOOT}" in line
    monkeypatch.setenv("LIFE_APP_API", "http://host.docker.internal:8054")
    monkeypatch.setattr(containers, "docker", lambda: "docker")
    monkeypatch.setattr(containers, "engine_alive", lambda: True)
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        out = f"aaa oldboot\nbbb {containers.BOOT}\nccc \n" if args[1] == "ps" else ""
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

    monkeypatch.setattr(containers.subprocess, "run", fake_run)
    assert containers.clean_up() == ["aaa", "ccc"]  # this process's own run stays
    assert f"label=life.home={containers.home_id()}" in calls[0]
    assert calls[1] == ["docker", "rm", "-f", "aaa", "ccc"]
    monkeypatch.delenv("LIFE_APP_API")
    assert containers.clean_up() == []  # no container runtime: nothing to look at


def test_the_runtime_follows_the_settings(life_home, me_conn, monkeypatch):
    monkeypatch.delenv("LIFE_APP_API", raising=False)
    assert containers.why_not() == "life 서버 밖에서는 앱을 컨테이너로 돌리지 않아요." and not containers.use_container()
    app = _app(me_conn)
    (life_home / "life.toml").write_text('app_runtime = "container"\n', encoding="utf-8")
    out = runner.run(app, "count", member_id=1)
    assert not out["ok"] and out["error"].startswith("앱을 컨테이너로 돌리지 못했어요")
    (life_home / "life.toml").write_text('app_runtime = "process"\n', encoding="utf-8")
    monkeypatch.setattr(containers, "why_not", lambda: None)
    assert not containers.use_container()
    assert runner.run(app, "count", member_id=1)["result"] == {"found": 0}  # in a process


def test_the_sdk_stands_alone_and_old_code_still_imports(tmp_path):
    """In a container there is no life: life_app imports nothing of it, and `from life.toolkit import
    AccountMissing` (what older app code says) still works there."""
    sdk = Path(life.__file__).resolve().parent.parent / "life_app"
    shutil.copytree(sdk, tmp_path / "life_app", ignore=shutil.ignore_patterns("__pycache__"))
    code = ("import sys\nimport life_app, life_app.run, life_app.remote, life_app.base, life_app.http,"
            " life_app.sources, life_app.browser\n"
            "assert not [m for m in sys.modules if m == 'life' or m.startswith('life.')], 'life imported'\n"
            "life_app.run.old_names()\n"
            "from life.toolkit import AccountMissing\nfrom life.tools.toolkit import ToolkitError\n"
            "assert AccountMissing is life_app.AccountMissing and ToolkitError is life_app.ToolkitError\nprint('ok')")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    out = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(tmp_path)!r})\n{code}"],
                         capture_output=True, text=True, env=env, timeout=120, cwd=tmp_path)
    assert out.stdout.strip() == "ok", out.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not on this machine")
def test_an_app_source_is_a_folder_with_its_history(life_home, me_conn):
    app = _app(me_conn)
    src = app_code.src_dir(app["id"])
    assert (src / "app.py").is_file() and (src / ".git").is_dir()
    app_code.save(app["id"], code=MORE + "\n# 2\n", spec=app["spec"], screen="<p>화면</p>", message="고침")
    assert (src / "spec.json").is_file() and (src / "screen.html").read_text(encoding="utf-8") == "<p>화면</p>"
    assert [h["message"] for h in app_code.history(app["id"])] == ["고침", "코드"]
    assert app_code.save(app["id"], spec=app["spec"]) is None  # nothing new: no commit

    old = app_code.apps_root() / "99"  # an app made before src/: its code moves in
    old.mkdir()
    (old / "app.py").write_text("def check(ctx):\n    pass\n", encoding="utf-8")
    assert app_code.read_code(99).startswith("def check") and not (old / "app.py").exists()


def test_the_answer_is_read_from_the_containers_output(life_home, monkeypatch, tmp_path):
    """The answer is the last line after the marker; the marker's own separator is no line break."""
    import json
    from types import SimpleNamespace

    from life_app.run import ANSWER

    monkeypatch.setenv("LIFE_APP_API", "http://host.docker.internal:8054")
    calls = []

    def fake_subprocess_run(args, **kw):
        calls.append(args)
        body = json.loads(kw["input"].decode("utf-8"))
        assert body["code_path"] == "/app/src/app.py" and body["folder"] == "/app"
        out = "noise\n" + ANSWER + json.dumps({"ok": True, "result": 3, "logs": ["a"]}) + "\n"
        return SimpleNamespace(stdout=out.encode("utf-8"), stderr=b"", returncode=0)

    monkeypatch.setattr(containers.subprocess, "run", fake_subprocess_run)
    src = tmp_path / "src"
    src.mkdir()
    got = containers.run({"app": {"id": 3}, "func": "f"}, src=src, files=tmp_path / "files",
                         state=tmp_path / "state", token="t", timeout=10)
    assert got == {"ok": True, "result": 3, "logs": ["a"]}
    assert containers.image() in calls[-1]

    (src / "requirements.txt").write_text("feedparser\n", encoding="utf-8")
    monkeypatch.setattr(containers, "image_ready", lambda name=None: True)
    name = containers.image_for(src, 3)
    assert name.startswith("life-app-3:") and name != containers.image()
    containers.run({"app": {"id": 3}, "func": "f"}, src=src, files=tmp_path / "files", state=tmp_path / "state",
                   token="t", timeout=10)
    assert name in calls[-1]
