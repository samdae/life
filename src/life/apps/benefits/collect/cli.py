"""`life collect`, `life parse`, `life sources`. docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

from life.core.db import conn as db


def _collect(args) -> int:
    from life.apps.benefits.collect.run import collect_all
    from life.apps.benefits.collect.sources import seed_sources

    connection = db.connect_policy()
    try:
        seed_sources(connection)
        result = collect_all(connection, only=getattr(args, "only", None) or None)
    finally:
        connection.close()
    print(
        f"수집 완료: 소스 {result['sources']}곳, 새 문서 {result['new_documents']}건, "
        f"변경 없음 {result['unchanged']}건, 오류 {len(result['errors'])}건"
    )
    for key, c in (result.get("catalog") or {}).items():
        print(f"  목록 {key}: {c['listed']:,}건 (새로 {c['new']}, 바뀜 {c['changed']}, 빠짐 {c['gone']})")
    for note in result.get("notices") or []:
        print(f"  알림 - {note['source']}: {note['notice']}")
    for err in result["errors"]:
        print(f"  오류 - {err['source']}: {err['error']}")
    return 1 if result["errors"] else 0


def _parse(args) -> int:
    from life.apps.benefits.collect.parse import parse_pending

    connection = db.connect_policy()
    try:
        result = parse_pending(connection)
    finally:
        connection.close()
    print(f"읽기 완료: 읽음 {result['parsed']}건, 건너뜀 {result['skipped']}건, 오류 {result['errors']}건")
    return 1 if result["errors"] else 0


def _sources(args) -> int:
    from life.apps.benefits.repo import policy as policy_repo

    connection = db.connect_policy()
    try:
        sources = policy_repo.list_sources(connection, enabled_only=False)
        if not sources:
            print("등록된 소스가 없습니다. `collect`를 한 번 실행하면 기본 소스가 등록됩니다.")
            return 0
        for source in sources:
            docs = policy_repo.list_documents(connection, source_id=source["id"])
            state = "사용" if source["enabled"] else "중지"
            checked = source["last_checked_at"] or "아직 확인 안 함"
            print(f"{source['key']}  [{state}]  {source['name']}  문서 {len(docs)}건  마지막 확인 {checked}")
            if source["last_error"]:
                print(f"    마지막 오류: {source['last_error']}")
    finally:
        connection.close()
    return 0


def register(subparsers) -> None:
    collect = subparsers.add_parser("collect", help="소스에서 새 문서를 수집합니다")
    collect.add_argument("--only", nargs="+", metavar="KEY", help="이 소스 키만 수집합니다")
    collect.set_defaults(func=_collect)

    parse = subparsers.add_parser("parse", help="수집한 문서를 텍스트와 섹션으로 나눕니다")
    parse.set_defaults(func=_parse)

    sources = subparsers.add_parser("sources", help="등록된 소스와 상태를 보여줍니다")
    sources.set_defaults(func=_sources)
