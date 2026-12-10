import argparse

import pytest

from life.apps.benefits.collect import cli
from life.apps.benefits.collect.sources import SEED_SOURCES
from life.apps.benefits.repo import policy as policy_repo


def build_parser():
    parser = argparse.ArgumentParser(prog="life")
    cli.register(parser.add_subparsers(dest="command", required=True))
    return parser


def test_register_defines_three_commands_with_func():
    parser = build_parser()
    for argv, name in ((["collect"], "_collect"), (["parse"], "_parse"), (["sources"], "_sources")):
        args = parser.parse_args(argv)
        assert callable(args.func) and args.func.__name__ == name


def test_collect_accepts_several_only_keys():
    args = build_parser().parse_args(["collect", "--only", "nts.press", "korea.tax-reform"])
    assert args.only == ["nts.press", "korea.tax-reform"]
    assert build_parser().parse_args(["collect"]).only is None


def test_sources_command_seeds_nothing_and_says_so(life_home, capsys):
    args = build_parser().parse_args(["sources"])
    assert args.func(args) == 0
    assert "등록된 소스가 없습니다" in capsys.readouterr().out


def test_collect_command_prints_korean_summary(life_home, capsys, monkeypatch):
    from life.apps.benefits.collect import run

    monkeypatch.setattr(run, "discover", lambda source, client, is_known: iter(()))
    args = build_parser().parse_args(["collect", "--only", "nts.press"])
    assert args.func(args) == 0
    out = capsys.readouterr().out
    assert "수집 완료" in out and "소스 1곳" in out and "새 문서 0건" in out


def test_collect_command_returns_1_on_errors_and_lists_them(life_home, capsys, monkeypatch):
    from life.apps.benefits.collect import run

    def boom(source, client, is_known):
        raise RuntimeError("접속 실패")

    monkeypatch.setattr(run, "discover", boom)
    args = build_parser().parse_args(["collect", "--only", "nts.press"])
    assert args.func(args) == 1
    out = capsys.readouterr().out
    assert "오류 1건" in out and "nts.press" in out and "접속 실패" in out


def test_parse_command(life_home, capsys):
    args = build_parser().parse_args(["parse"])
    assert args.func(args) == 0
    assert "읽기 완료" in capsys.readouterr().out


def test_sources_command_lists_state(life_home, policy_conn, capsys):
    for seed in SEED_SOURCES:
        policy_repo.upsert_source(policy_conn, key=seed["key"], name=seed["name"], domain=seed["domain"],
                                  kind=seed["kind"], url=seed["url"], config=seed["config"])
    source = policy_repo.list_sources(policy_conn)[0]
    policy_repo.mark_source_checked(policy_conn, source["id"], error="HTTP 500")
    args = build_parser().parse_args(["sources"])
    assert args.func(args) == 0
    out = capsys.readouterr().out
    assert "nts.yearend.guide" in out and "마지막 오류: HTTP 500" in out
