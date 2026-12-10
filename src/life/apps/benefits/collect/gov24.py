"""정부24 공공서비스(혜택) catalog. See docs/IMPLEMENTATION.md section 7.6.

The whole list (about 11,000 services) and the support-condition codes of every service are
read through the 공공데이터포털 API in about 25 requests and stored in catalog_entries. No LLM.
"""

from __future__ import annotations

import hashlib
import json
import logging

from life.core import config
from life.core.http import FetchError, PoliteClient
from life.apps.benefits.repo import policy as policy_repo

log = logging.getLogger("life.collect.gov24")

BASE_URL = "https://api.odcloud.kr/api/gov24/v3"
KEY_FILE = "data_go_kr.key"
PER_PAGE = 1000
MAX_PAGES = 40
# Fields that change without the service changing: they do not count for content_hash.
_NOISE = ("조회수", "수정일시", "등록일시")
# A listing this much smaller than the last one is treated as a broken answer, not as services
# that ended: nothing is marked gone.
MIN_SHARE_OF_KNOWN = 0.8

NO_KEY_MESSAGE = (
    "공공데이터포털 인증키가 없습니다. 공공데이터포털에서 '행정안전부_대한민국 공공서비스(혜택) 정보' "
    "활용신청을 하고 받은 키를 secrets 폴더의 data_go_kr.key 파일에 넣으세요."
)


class NoKey(Exception):
    pass


def api_key() -> str | None:
    configured = config.settings().data_go_kr_key
    if configured:
        return configured.strip()
    path = config.secrets_dir() / KEY_FILE
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig").strip().strip("\"'")
    return text or None


def _fetch_all(client: PoliteClient, endpoint: str, key: str, per_page: int) -> list[dict]:
    rows: list[dict] = []
    total = None
    for page in range(1, MAX_PAGES + 1):
        response = client.get(f"{BASE_URL}/{endpoint}",
                              headers={"Authorization": f"Infuser {key}"},
                              params={"page": page, "perPage": per_page, "returnType": "JSON"})
        try:
            data = response.json()
        except ValueError as exc:
            raise FetchError(f"{endpoint}: 응답이 JSON이 아닙니다") from exc
        page_rows = data.get("data") or []
        total = data.get("totalCount", total)
        rows.extend(r for r in page_rows if isinstance(r, dict))
        if not page_rows or (isinstance(total, int) and len(rows) >= total):
            break
    if isinstance(total, int) and len(rows) < total:
        raise FetchError(f"{endpoint}: {total}건 중 {len(rows)}건만 받았습니다")
    return rows


def entry_hash(fields: dict, conds: dict) -> str:
    stable = {k: v for k, v in fields.items() if k not in _NOISE}
    text = json.dumps({"f": stable, "c": conds}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _to_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def to_rows(services: list[dict], conditions: list[dict]) -> list[dict]:
    conds_by_id = {}
    for c in conditions:
        sid = str(c.get("서비스ID") or "")
        if sid:
            conds_by_id[sid] = {k: v for k, v in c.items() if k.startswith("JA")}
    rows = []
    for s in services:
        sid = str(s.get("서비스ID") or "").strip()
        title = str(s.get("서비스명") or "").strip()
        if not sid or not title:
            continue
        conds = conds_by_id.get(sid, {})
        rows.append({
            "ext_id": sid,
            "title": title,
            "agency": s.get("소관기관명"),
            "agency_type": s.get("소관기관유형"),
            "agency_code": s.get("소관기관코드"),
            "user_kinds": s.get("사용자구분"),
            "views": _to_int(s.get("조회수")),
            "fields": s,
            "conds": conds,
            "content_hash": entry_hash(s, conds),
        })
    return rows


def sync(conn, source: dict, client: PoliteClient) -> dict:
    """Read the whole catalog and store it. Raises NoKey or FetchError."""
    key = api_key()
    if not key:
        raise NoKey(NO_KEY_MESSAGE)
    per_page = int((source.get("config") or {}).get("per_page") or PER_PAGE)
    services = _fetch_all(client, "serviceList", key, per_page)
    conditions = _fetch_all(client, "supportConditions", key, per_page)
    rows = to_rows(services, conditions)
    known = policy_repo.count_catalog_entries(conn, source["id"])
    if known and len(rows) < known * MIN_SHARE_OF_KNOWN:
        raise FetchError(f"목록이 {known}건에서 {len(rows)}건으로 줄어 이번 결과는 저장하지 않습니다")
    stats = policy_repo.sync_catalog_entries(conn, source["id"], rows)
    stats["listed"] = len(rows)
    log.info("gov24: %s", stats)
    return stats
