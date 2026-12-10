"""The command `life ask "질문" [--item ID]` (life/assistant/chat/cli.py): one question answered from
the sources, printed with its citations."""

from __future__ import annotations

import argparse

from life.assistant.chat import cli as chat_cli
from life.core.llm.fake import FakeProvider


def parse(*argv):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command")
    chat_cli.register(sub)
    return p.parse_args(list(argv))


def run(capsys, *argv):
    args = parse(*argv)
    code = args.func(args)
    return code, capsys.readouterr().out


def test_the_command_takes_a_question_and_an_item():
    a = parse("ask", "질문", "--item", "4")
    assert (a.question, a.item) == ("질문", 4)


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
