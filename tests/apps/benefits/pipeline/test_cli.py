import argparse

import pytest

from life.apps.benefits.repo import runs as runs_repo
from life.core.llm.fake import FakeProvider
from life.apps.benefits.pipeline import cli
from life.assistant.chat import cli as chat_cli


def parse(*argv):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command")
    cli.register(sub)
    chat_cli.register(sub)
    return p.parse_args(list(argv))


def run(capsys, *argv):
    args = parse(*argv)
    code = args.func(args)
    return code, capsys.readouterr().out


def test_register_all_commands():
    assert parse("run-daily", "--steps", "brief,push", "--max-llm-calls", "3").max_llm_calls == 3
    assert parse("extract", "--limit", "2").limit == 2
    assert parse("match", "--force").force is True
    assert parse("brief").command == "brief"
    a = parse("ask", "질문", "--item", "4")
    assert (a.question, a.item) == ("질문", 4)


def test_brief_and_match_empty(life_home, capsys, monkeypatch):
    monkeypatch.setattr(cli, "get_provider", lambda: FakeProvider())
    code, out = run(capsys, "brief")
    assert code == 0 and "브리핑" in out
    code, out = run(capsys, "match")
    assert code == 0 and "프로필" in out
    code, out = run(capsys, "extract")
    assert code == 0 and "추출 완료" in out


def test_run_daily_invalid_and_subset(life_home, capsys, monkeypatch):
    code, out = run(capsys, "run-daily", "--steps", "bogus")
    assert code == 1 and "bogus" in out
    code, out = run(capsys, "run-daily", "--steps", "brief")
    assert code == 0 and "ok" in out
    # PowerShell passes an unquoted a,b as two arguments
    assert parse("run-daily", "--steps", "brief", "push", "--max-llm-calls", "3").steps == ["brief", "push"]
    code, out = run(capsys, "run-daily", "--steps", "brief", "bogus,push")
    assert code == 1 and "bogus" in out and "brief" not in out.split("(")[0]


def test_run_daily_waits_for_the_run_before_it(life_home, me_conn, capsys, monkeypatch):
    """The dawn judging run (--wait) starts once the collecting run before it has ended."""
    assert parse("run-daily", "--steps", "brief").wait == 0
    running = runs_repo.start_run(me_conn, "daily")  # this process: alive, so it counts as going
    code, out = run(capsys, "run-daily", "--steps", "brief")
    assert code == 1 and "이미 실행 중" in out
    code, out = run(capsys, "run-daily", "--steps", "brief", "--wait", "0.0001")
    assert code == 1 and "끝나지 않아 시작하지 않았습니다" in out

    waited = []

    def collect_ends(seconds):
        waited.append(seconds)
        runs_repo.finish_run(me_conn, running, status="ok")

    monkeypatch.setattr(cli, "_sleep", collect_ends)
    code, out = run(capsys, "run-daily", "--steps", "brief", "--wait", "120")
    assert code == 0 and "ok" in out and waited == [cli.WAIT_POLL_SECONDS]


def test_ask_prints_answer(life_home, capsys, monkeypatch, put_item):
    put_item()
    resp = {"ask": {"answer": "공제됩니다.", "uncertain": False, "missing": [], "followups": [],
                    "citations": [{"file": "sources/1.txt", "quote": "월세액의 15%를 세액공제"}]}}
    monkeypatch.setattr(chat_cli, "get_provider", lambda: FakeProvider(resp))
    code, out = run(capsys, "ask", "월세 세액공제")
    assert code == 0 and "공제됩니다." in out and "확인됨" in out and "문서" in out


def test_ask_failure(life_home, capsys, monkeypatch):
    monkeypatch.setattr(chat_cli, "get_provider", lambda: FakeProvider())
    code, out = run(capsys, "ask", "질문")
    assert code == 1 and "답변을 만들지 못했습니다" in out
