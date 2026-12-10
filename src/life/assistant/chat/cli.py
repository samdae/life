"""The chat's command: `life ask "질문"` answers one question from the sources, in the terminal."""

from __future__ import annotations

import argparse

from life.assistant.chat import ask
from life.assistant.chat import repo as chat_repo
from life.core.db import conn as db_conn
from life.core.llm.provider import LLMError, get_provider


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
    p = subparsers.add_parser("ask", help="수집된 자료로 질문에 답합니다")
    p.add_argument("question", help="질문")
    p.add_argument("--item", type=int, help="질문이 가리키는 항목 id")
    p.set_defaults(func=_cmd_ask)
