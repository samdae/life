"""정부24 catalog collection over a fake API (no network)."""

from __future__ import annotations

import json

import httpx
import pytest

from life.core import config
from life.apps.benefits.collect import gov24
from life.core.http import FetchError, PoliteClient
from life.apps.benefits.collect.run import collect_all
from life.apps.benefits.collect.sources import seed_sources
from life.apps.benefits.repo import policy as policy_repo

KEY = "test-key-123"


def service(sid: str, title: str, **over) -> dict:
    row = {"서비스ID": sid, "서비스명": title, "소관기관명": "보건복지부", "소관기관유형": "중앙행정기관",
           "소관기관코드": "1352000", "사용자구분": "개인", "조회수": "10", "수정일시": "20261101120000",
           "지원내용": "○ 월 10만원 지원", "지원대상": "○ 만 8세 미만 아동"}
    row.update(over)
    return row


def condition(sid: str, **codes) -> dict:
    return {"서비스ID": sid, "JA0101": None, "JA0102": None, "JA0110": 0, "JA0111": 7, **codes}


class FakeApi:
    """Serves serviceList and supportConditions in pages, and records the requests."""

    def __init__(self, services: list[dict], conditions: list[dict]):
        self.data = {"serviceList": services, "supportConditions": conditions}
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers.get("Authorization") != f"Infuser {KEY}":
            return httpx.Response(401, content=b'{"code": -4}')
        endpoint = request.url.path.rsplit("/", 1)[-1]
        rows = self.data[endpoint]
        page, per = int(request.url.params["page"]), int(request.url.params["perPage"])
        chunk = rows[(page - 1) * per:page * per]
        body = {"page": page, "perPage": per, "totalCount": len(rows), "currentCount": len(chunk), "data": chunk}
        return httpx.Response(200, content=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                              headers={"content-type": "application/json"})

    def client(self) -> PoliteClient:
        return PoliteClient(delay_sec=0, transport=httpx.MockTransport(self.handler))


@pytest.fixture
def key_file(life_home):
    path = config.secrets_dir() / gov24.KEY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("﻿" + KEY + "\n", encoding="utf-8")
    return path


@pytest.fixture
def source(policy_conn):
    seed_sources(policy_conn)
    return next(s for s in policy_repo.list_sources(policy_conn) if s["key"] == "gov24.services")


def three():
    services = [service("A1", "아동수당"), service("A2", "부모급여"), service("A3", "첫만남이용권")]
    conditions = [condition("A1"), condition("A2", JA0102="Y"), condition("A3")]
    return services, conditions


def test_api_key_comes_from_the_secrets_file_or_the_setting(life_home, key_file, monkeypatch):
    assert gov24.api_key() == KEY
    monkeypatch.setenv("LIFE_DATA_GO_KR_KEY", " other ")
    assert gov24.api_key() == "other"
    monkeypatch.delenv("LIFE_DATA_GO_KR_KEY")
    key_file.unlink()
    assert gov24.api_key() is None


def test_sync_reads_every_page_with_the_key_in_a_header(policy_conn, key_file, source):
    services, conditions = three()
    api = FakeApi(services, conditions)
    source = {**source, "config": {**source["config"], "per_page": 2}}
    with api.client() as client:
        stats = gov24.sync(policy_conn, source, client)
    assert stats == {"new": 3, "changed": 0, "unchanged": 0, "gone": 0, "listed": 3}
    pages = [(r.url.path.rsplit("/", 1)[-1], r.url.params["page"]) for r in api.requests]
    assert pages == [("serviceList", "1"), ("serviceList", "2"),
                     ("supportConditions", "1"), ("supportConditions", "2")]
    assert all(KEY not in str(r.url) for r in api.requests)  # never in the address
    entries = policy_repo.list_catalog_entries(policy_conn)
    assert [e["ext_id"] for e in entries] == ["A1", "A2", "A3"]
    a2 = entries[1]
    assert a2["agency_type"] == "중앙행정기관" and a2["views"] == 10
    assert a2["conds"]["JA0102"] == "Y" and "서비스ID" not in a2["conds"]


def test_second_sync_counts_changes_and_ignores_noise(policy_conn, key_file, source):
    services, conditions = three()
    services += [service("A4", "양육수당"), service("A5", "육아휴직급여")]
    with FakeApi(services, conditions).client() as client:
        gov24.sync(policy_conn, source, client)
    first = {e["ext_id"]: e for e in policy_repo.list_catalog_entries(policy_conn)}
    services[0] = {**services[0], "조회수": "99", "수정일시": "20261201000000"}  # noise only
    services[1] = {**services[1], "지원내용": "○ 월 100만원 지원"}                  # a real change
    del services[2], conditions[2]                                                  # gone
    with FakeApi(services, conditions).client() as client:
        stats = gov24.sync(policy_conn, source, client)
    assert stats == {"new": 0, "changed": 1, "unchanged": 3, "gone": 1, "listed": 4}
    now = {e["ext_id"]: e for e in policy_repo.list_catalog_entries(policy_conn, active_only=False)}
    assert now["A1"]["content_hash"] == first["A1"]["content_hash"] and now["A1"]["views"] == 99
    assert now["A2"]["content_hash"] != first["A2"]["content_hash"]
    assert now["A3"]["gone_at"] is not None
    assert policy_repo.count_catalog_entries(policy_conn) == 4


def test_a_much_shorter_listing_is_not_stored(policy_conn, key_file, source):
    services = [service(f"S{i}", f"서비스 {i}") for i in range(10)]
    with FakeApi(services, []).client() as client:
        gov24.sync(policy_conn, source, client)
    with FakeApi(services[:5], []).client() as client, pytest.raises(FetchError):
        gov24.sync(policy_conn, source, client)
    assert policy_repo.count_catalog_entries(policy_conn) == 10


def test_a_short_answer_from_the_api_is_an_error(policy_conn, key_file, source):
    class Short(FakeApi):
        def handler(self, request):
            response = super().handler(request)
            body = json.loads(response.content)
            body["totalCount"] = 50  # says 50, then runs out
            return httpx.Response(200, content=json.dumps(body).encode(), headers=response.headers)

    with Short(*three()).client() as client, pytest.raises(FetchError, match="50건 중 3건"):
        gov24.sync(policy_conn, source, client)


def test_collect_without_a_key_is_a_notice_not_an_error(policy_conn, source):
    api = FakeApi(*three())
    result = collect_all(policy_conn, only=["gov24.services"], client=api.client())
    assert result["errors"] == [] and api.requests == []
    assert result["notices"][0]["source"] == "gov24.services"
    assert "data_go_kr.key" in result["notices"][0]["notice"]
    row = next(s for s in policy_repo.list_sources(policy_conn) if s["key"] == "gov24.services")
    assert row["last_checked_at"] and "인증키" in row["last_error"]


def test_collect_with_a_key_reports_the_catalog(policy_conn, key_file, source):
    result = collect_all(policy_conn, only=["gov24.services"], client=FakeApi(*three()).client())
    assert result["errors"] == [] and result["new_documents"] == 0
    assert result["catalog"]["gov24.services"]["new"] == 3
    row = next(s for s in policy_repo.list_sources(policy_conn) if s["key"] == "gov24.services")
    assert row["last_error"] is None
