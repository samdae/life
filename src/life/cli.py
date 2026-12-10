"""Command line entry point. See docs/impl/10-core.md section 11."""

from __future__ import annotations

import argparse
import importlib
import logging
import sys

from life.core import backup, config
from life.core.db import conn as db_conn
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import runs as runs_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm import usage

log = logging.getLogger("life.cli")

_OPTIONAL_COMMAND_MODULES = ("life.apps.benefits.collect.cli", "life.apps.benefits.pipeline.cli",
                             "life.assistant.chat.cli", "life.cli_web")


def cmd_init(args: argparse.Namespace) -> int:
    for folder in (config.raw_dir(), config.text_dir(), config.work_dir(), config.logs_dir(),
                   config.secrets_dir()):
        folder.mkdir(parents=True, exist_ok=True)
    db_conn.init_all()
    print("초기화를 마쳤습니다.")
    print(f"홈 폴더: {config.home()}")
    print(f"데이터 폴더: {config.data_dir()}")
    print(f"정책 DB: {config.policy_db_path()}")
    print(f"개인 DB: {config.me_db_path()}")
    print(f"로그 폴더: {config.logs_dir()}")
    return 0


def _grouped(conn, table: str, column: str) -> list[tuple[str, int]]:
    rows = conn.execute(
        f"SELECT {column} AS k, COUNT(*) AS n FROM {table} GROUP BY {column} ORDER BY {column}")
    return [(r["k"], r["n"]) for r in rows.fetchall()]


def _fmt(pairs: list[tuple[str, int]]) -> str:
    return ", ".join(f"{k} {n}" for k, n in pairs) if pairs else "없음"


def cmd_status(args: argparse.Namespace) -> int:
    db_conn.init_all()
    policy = db_conn.connect_policy()
    me = db_conn.connect_me()
    try:
        n_sources = policy.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        n_enabled = policy.execute("SELECT COUNT(*) FROM sources WHERE enabled=1").fetchone()[0]
        pending = policy.execute(
            "SELECT COUNT(*) FROM sections WHERE status='pending'").fetchone()[0]
        n_questions = len(benefit_repo.list_questions(me, status="open"))
        runs = runs_repo.list_runs(me, limit=5)

        print(f"출처: {n_sources}개 (사용 {n_enabled}개)")
        print(f"문서: {_fmt(_grouped(policy, 'documents', 'status'))}")
        print(f"항목: {_fmt(_grouped(policy, 'items', 'status'))}")
        print(f"추출 대기 섹션: {pending}개")
        listed = policy_repo.count_catalog_entries(policy)
        if listed:
            made = policy.execute("SELECT COUNT(*) FROM catalog_entries WHERE gone_at IS NULL AND item_id IS NOT NULL"
                                  ).fetchone()[0]
            print(f"정부24 목록: {listed:,}건 (내게 해당할 수 있어 항목으로 만든 것 {made:,}건)")
        print(f"답을 기다리는 질문: {n_questions}개")
        days = usage.by_day(7)
        cap = config.settings().max_llm_tokens_per_day
        today = next((d for d in days if d["day"] == config.today_local().isoformat()), None)
        cap_text = f" / 하루 한도 {cap:,}" if cap > 0 else " / 하루 한도 없음"
        if today:
            cost = f", 약 ${today['usd']:.2f}" if today["usd"] else ""
            print(f"LLM 사용량(오늘): 호출 {today['calls']}번, 토큰 {today['total']:,}"
                  f" (입력 {today['input']:,}, 그중 캐시 {today['cached']:,}, 출력 {today['output']:,}{cost}){cap_text}")
        else:
            print(f"LLM 사용량(오늘): 없음{cap_text}")
        if days:
            week = sum(d["total"] for d in days)
            week_usd = sum(d["usd"] for d in days)
            cost = f", 약 ${week_usd:.2f}" if week_usd else ""
            print(f"LLM 사용량(최근 7일): 호출 {sum(d['calls'] for d in days)}번, 토큰 {week:,}{cost}")
        if runs:
            print("최근 실행:")
            for r in runs:
                line = f"  {r['started_at']} {r['job']} {r['status']}"
                if r.get("error"):
                    line += f" ({r['error']})"
                print(line)
        else:
            print("최근 실행: 없음")
    finally:
        policy.close()
        me.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="life", description="life: 한국 정책 문서 수집과 개인 브리핑")
    sub = parser.add_subparsers(dest="command", metavar="<명령>")
    init_p = sub.add_parser("init", help="폴더와 데이터베이스를 만듭니다")
    init_p.set_defaults(func=cmd_init)
    status_p = sub.add_parser("status", help="저장된 데이터의 현황을 보여줍니다")
    status_p.set_defaults(func=cmd_status)
    backup.register(sub)
    for modname in _OPTIONAL_COMMAND_MODULES:
        try:
            module = importlib.import_module(modname)
        except ImportError as exc:
            log.warning("skipping command module %s: %s", modname, exc)
            continue
        module.register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    config.setup_logging()
    parser = build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 2
    return int(func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
