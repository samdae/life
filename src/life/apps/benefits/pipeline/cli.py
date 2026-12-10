"""Pipeline commands. See docs/IMPLEMENTATION.md section 8.9."""

from __future__ import annotations

import argparse
import time

from life.core import config
from life.core.db import conn as db_conn
from life.apps.benefits.repo import runs as runs_repo
from life.core.profile import repo as profile_repo
from life.assistant.chat import repo as chat_repo
from life.core.llm.provider import Budget, LLMError, get_provider
from life.assistant.chat import ask
from life.apps.benefits.pipeline import brief, daily, extract, lifecycle, match, point

_STOP_LABELS = {"quota": "사용 한도에 도달해 멈췄습니다",
                "budget": "호출 수나 오늘의 토큰 상한을 다 써서 멈췄습니다 (남은 것은 다음 실행에서 이어집니다)",
                "llm_error": "LLM 실행 오류로 멈췄습니다"}


def _budget(n: int | None = None) -> Budget:
    return Budget(n or config.settings().max_llm_calls_per_run)


WAIT_POLL_SECONDS = 60
_sleep = time.sleep  # tests replace it


def _wait_until_free(minutes: float) -> bool:
    """Wait until no daily run is going, looking once a minute. False when one still is after
    `minutes`. The dawn judging run waits so for the collecting run before it (both start at
    once when the PC was off at their times)."""
    deadline = time.monotonic() + minutes * 60
    while True:
        family = db_conn.connect_family()
        try:
            busy = runs_repo.has_running_run(family, "daily")
        finally:
            family.close()
        if not busy:
            return True
        if time.monotonic() >= deadline:
            return False
        _sleep(WAIT_POLL_SECONDS)


def _cmd_run_daily(args: argparse.Namespace) -> int:
    steps = daily.ALL_STEPS
    if args.steps:
        # "a,b" and "a b" both work: PowerShell turns an unquoted a,b into two arguments.
        steps = tuple(s.strip() for chunk in args.steps for s in chunk.split(",") if s.strip())
        unknown = [s for s in steps if s not in daily.ALL_STEPS]
        if unknown:
            print(f"알 수 없는 단계입니다: {', '.join(unknown)} (사용 가능: {', '.join(daily.ALL_STEPS)})")
            return 1
    if args.wait and not _wait_until_free(args.wait):
        print(f"앞의 작업이 {args.wait:g}분 안에 끝나지 않아 시작하지 않았습니다.")
        return 1
    stats = daily.run_daily(steps=steps, max_llm_calls=args.max_llm_calls)
    if stats.get("skipped") == "already_running":
        print("이미 실행 중인 작업이 있어 시작하지 않았습니다.")
        return 1
    print(f"일일 작업 결과: {stats['status']}")
    for name, result in stats["steps"].items():
        print(f"  {name}: {result}")
    if stats.get("stopped"):
        print(_STOP_LABELS.get(stats["stopped"], stats["stopped"]))
    return 1 if stats["status"] == "error" else 0


def _cmd_extract(args: argparse.Namespace) -> int:
    policy = db_conn.connect_policy()
    profile = None
    if not args.all_news and not args.doc:
        me = db_conn.connect_me()
        try:
            profile = profile_repo.get_profile(me) or None
        finally:
            me.close()
    try:
        result = extract.extract_pending(policy, get_provider(), budget=_budget(args.max_llm_calls),
                                         limit=args.limit, document_id=args.doc, profile=profile)
    except LLMError as exc:
        print(f"LLM을 사용할 수 없습니다: {exc}")
        return 1
    finally:
        policy.close()
    print(f"추출 완료: 섹션 {result['sections']}개(그중 새 줄만 읽은 것 {result['partial']}개), "
          f"새 항목 {result['items_new']}개, 갱신 {result['items_updated']}개, 오류 {result['errors']}개")
    print(f"  읽지 않음: 요약 자료가 있는 책자·상세본 {result['skipped_reference']}개, "
          f"이미 읽은 내용 {result['skipped_seen']}개 / 내 상황과 관련 없어 미룬 소식 {result['deferred']}개")
    if result["stopped"]:
        print(_STOP_LABELS.get(result["stopped"], result["stopped"]))
    return 0


def _cmd_match(args: argparse.Namespace) -> int:
    policy = db_conn.connect_policy()
    me = db_conn.connect_me()
    try:
        provider = get_provider()
        budget = _budget(args.max_llm_calls)
        lifecycle.refresh_item_statuses(policy)
        point.ensure_point(me, provider, budget=budget)
        result = match.match_all(policy, me, provider, budget=budget, force=args.force)
    except LLMError as exc:
        print(f"LLM을 사용할 수 없습니다: {exc}")
        return 1
    finally:
        policy.close()
        me.close()
    if result["skipped"] == "empty_profile":
        print("프로필이 비어 있어 판정하지 않았습니다. 프로필을 먼저 입력하세요.")
        return 0
    cat = result.get("catalog") or {}
    if cat.get("entries"):
        print(f"정부24 목록 {cat['entries']:,}건: 해당 가능 {cat['pass']:,}건, 코드로 제외 {cat['fail']:,}건, "
              f"답을 기다림 {cat['waiting']:,}건 (새 항목 {cat['new_items']}건, 갱신 {cat['updated_items']}건, "
              f"종료 {cat['ended_items']}건)")
    print(f"판정 완료: 유지 {result['kept']}건, 자동 제외 {result['prefiltered']}건, "
          f"간단 검토 {result['triaged']}건(제외 {result['triaged_out']}건), 판정 {result['judged']}건, "
          f"등급 표시 {result.get('classified', 0)}건, 새 질문 {result['questions']}건, 대기 {result['pending']}건")
    if result["stopped"]:
        print(_STOP_LABELS.get(result["stopped"], result["stopped"]))
    return 0


def _cmd_brief(args: argparse.Namespace) -> int:
    policy = db_conn.connect_policy()
    me = db_conn.connect_me()
    try:
        lifecycle.refresh_item_statuses(policy)
        result = brief.build_briefing(policy, me)
    finally:
        policy.close()
        me.close()
    print(f"{result['title']}: 항목 {result['entry_count']}건, 알림 대상 {result['notify_count']}건")
    for section in result["body"]["sections"]:
        if section["entries"]:
            print(f"[{section['title']}]")
            for entry in section["entries"]:
                print(f"  - {entry['headline']}")
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    try:
        provider = get_provider()
        ask_id = ask.submit_question(args.question, args.item)
        while True:
            me = db_conn.connect_me()
            try:
                row = chat_repo.get_ask(me, ask_id)
            finally:
                me.close()
            if row["status"] in ("done", "error"):
                break
            if not ask.process_next(provider):
                break
    except LLMError as exc:
        print(f"LLM을 사용할 수 없습니다: {exc}")
        return 1
    if row["status"] != "done":
        print(f"답변을 만들지 못했습니다: {row.get('error') or '알 수 없는 오류'}")
        return 1
    answer = row["answer"]
    print(answer["answer"])
    if answer["uncertain"]:
        print("(확실하지 않은 답입니다)")
    for i, c in enumerate(answer["citations"], 1):
        mark = "확인됨" if c["verified"] else "원문에서 확인 못 함"
        print(f"  [{i}] ({mark}) {c['quote']}")
        if c.get("doc_title"):
            print(f"      출처: {c['doc_title']} {c.get('doc_url') or ''}".rstrip())
    for m in answer["missing"]:
        print(f"  알려주면 더 정확해져요: {m['question']}")
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser("run-daily", help="수집부터 알림까지 하루치 작업을 실행합니다")
    p.add_argument("--steps", nargs="+", metavar="단계",
                   help="실행할 단계. 쉼표나 공백으로 구분 (기본: 전부)")
    p.add_argument("--max-llm-calls", type=int, dest="max_llm_calls", help="LLM 호출 상한")
    p.add_argument("--wait", type=float, metavar="분", default=0,
                   help="다른 일일 작업이 돌고 있으면 끝날 때까지 이만큼 기다립니다 (기본: 기다리지 않음)")
    p.set_defaults(func=_cmd_run_daily)

    p = subparsers.add_parser("extract", help="대기 중인 섹션에서 항목을 추출합니다")
    p.add_argument("--limit", type=int, help="처리할 섹션 수 상한")
    p.add_argument("--doc", type=int, help="이 문서 id의 섹션만 처리 (내 상황과의 관련은 보지 않음)")
    p.add_argument("--all-news", action="store_true", dest="all_news",
                   help="내 상황과 관련 없어 보이는 소식도 읽음")
    p.add_argument("--max-llm-calls", type=int, dest="max_llm_calls", help="LLM 호출 상한")
    p.set_defaults(func=_cmd_extract)

    p = subparsers.add_parser("match", help="항목이 나에게 해당하는지 판정합니다")
    p.add_argument("--force", action="store_true", help="이미 판정한 항목도 다시 판정")
    p.add_argument("--max-llm-calls", type=int, dest="max_llm_calls", help="LLM 호출 상한")
    p.set_defaults(func=_cmd_match)

    p = subparsers.add_parser("brief", help="오늘의 브리핑을 만듭니다")
    p.set_defaults(func=_cmd_brief)

    p = subparsers.add_parser("ask", help="수집된 자료로 질문에 답합니다")
    p.add_argument("question", help="질문")
    p.add_argument("--item", type=int, help="질문이 가리키는 항목 id")
    p.set_defaults(func=_cmd_ask)
