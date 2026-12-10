"""Web commands: serve, set-password, push-test. See docs/impl/12-core-web.md section 1."""

from __future__ import annotations

import argparse
import os
import getpass
import sys

from life.core import config
from life.core.db import conn as db_conn


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from life.boot import create_app

    port = args.port if args.port is not None else config.settings().port
    config.logs_dir()
    # Where an app's container finds life's app API (tools/appkit/containers.py); compose.yaml sets its own.
    os.environ.setdefault("LIFE_APP_API", f"http://host.docker.internal:{port}")
    uvicorn.run(create_app(), host=args.host, port=port, log_level="info")
    return 0


def cmd_set_password(args: argparse.Namespace) -> int:
    """The password of the first member, or of the member given (a family member who forgot it)."""
    from life.core import family as family_repo
    from life.core import auth

    member_id = args.member if getattr(args, "member", None) is not None else db_conn.OWNER_ID
    db_conn.init_all()
    family = db_conn.connect_family()
    try:
        member = family_repo.get_member(family, member_id)
    finally:
        family.close()
    if member is None or member["status"] != "active":
        print(f"{member_id}번 구성원이 없어요.", file=sys.stderr)
        return 1
    first = getpass.getpass(f"{member['name']}의 새 비밀번호 ({auth.min_password_length()}자 이상): ")
    message = auth.validate_new_password(first)
    if message:
        print(message, file=sys.stderr)
        return 1
    second = getpass.getpass("한 번 더 입력: ")
    if first != second:
        print("두 번 입력한 비밀번호가 달라요. 다시 실행해 주세요.", file=sys.stderr)
        return 1
    family = db_conn.connect_family()
    try:
        auth.set_password(family, first, member_id)  # their logins made with the old one end here
    finally:
        family.close()
    print("비밀번호를 저장했어요. 이미 로그인한 기기는 다시 로그인해야 해요.")
    return 0


def cmd_push_test(args: argparse.Namespace) -> int:
    from life.core import push

    db_conn.init_all()
    family = db_conn.connect_family()  # every member's devices
    try:
        result = push.send_push(family, {"title": "life 알림 확인", "body": "알림이 잘 도착했어요.",
                                         "url": "/settings"})
    finally:
        family.close()
    print(f"보냄 {result['sent']}건, 만료로 삭제 {result['removed']}건, 실패 {result['failed']}건")
    return 0 if result["failed"] == 0 else 1


def register(subparsers) -> None:
    serve = subparsers.add_parser("serve", help="웹 서버를 시작합니다")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=None)
    serve.set_defaults(func=cmd_serve)

    password = subparsers.add_parser("set-password", help="로그인 비밀번호를 정합니다")
    password.add_argument("--member", type=int, default=None,
                          help="구성원 번호 (설정 > 가족에 보여요). 없으면 첫 구성원(관리자)")
    password.set_defaults(func=cmd_set_password)

    test = subparsers.add_parser("push-test", help="등록된 기기에 테스트 알림을 보냅니다")
    test.set_defaults(func=cmd_push_test)
