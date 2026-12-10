"""Where an app's code keeps its records: the database, or memory in a test run. Both check every value
against the spec, like every other write (life.tools.appkit.store). docs/impl/21-tools-toolkit.md"""

from __future__ import annotations

import json
from datetime import datetime

from life.tools.toolkit.errors import ToolkitError


class DbRecords:
    """A real run's records: the app's own, in the member's database."""

    def __init__(self, member_id: int, app_id: int):
        from life.core.db import conn as db_conn
        from life.tools.appkit import repo as app_repo

        self.conn = db_conn.connect_member(member_id)
        self.app = app_repo.get_app(self.conn, app_id)
        if self.app is None:
            self.conn.close()
            raise ToolkitError("앱을 찾지 못했어요.")

    def _own(self, record_id) -> dict:
        """The record, when it is one of this app's: an app's code never reaches another app's."""
        from life.tools.appkit import repo as app_repo

        rec = app_repo.get_record(self.conn, record_id) if isinstance(record_id, int) else None
        if rec is None or rec["app_id"] != self.app["id"]:
            raise ToolkitError("기록을 찾지 못했어요.")
        return rec

    def list(self, coll: str) -> list[dict]:
        from life.tools.appkit import spec as app_spec
        from life.tools.appkit import store
        from life.tools.appkit import repo as app_repo

        key = app_spec.collection(self.app["spec"], coll)["key"]
        return [store.record_view(r) for r in app_repo.list_records(self.conn, self.app["id"], key)]

    def add(self, coll: str, values: dict) -> dict:
        from life.tools.appkit import store

        return store.add(self.conn, self.app, coll, values)

    def update(self, record: dict, values: dict) -> dict:
        from life.tools.appkit import store

        return store.update(self.conn, self.app, self._own(record["id"]), values, merge=True)

    def remove(self, record_id: int) -> None:
        from life.tools.appkit import repo as app_repo

        app_repo.delete_record(self.conn, self._own(record_id)["id"])

    def set_single(self, coll: str, values: dict) -> dict:
        from life.tools.appkit import store

        return store.set_single(self.conn, self.app, coll, values)

    def close(self) -> None:
        self.conn.close()

    def dump(self) -> dict | None:
        return None


class MemoryRecords:
    """A test run's records: the seed, then what the code writes (checked by the spec all the same)."""

    def __init__(self, spec: dict, seed: list[dict]):
        from life.tools.appkit import spec as app_spec

        self.spec = spec
        self.rows: list[dict] = []
        now = datetime.now().isoformat(timespec="seconds")
        for s in seed or []:
            try:
                values = app_spec.clean_record(spec, s.get("collection"), s.get("values"))
            except app_spec.SpecError:
                continue
            self.rows.append({"id": len(self.rows) + 1, "collection": s["collection"], "values": values,
                              "created_at": now, "updated_at": now})
        self.written = 0

    def _key(self, coll: str) -> dict:
        from life.tools.appkit import spec as app_spec

        return app_spec.collection(self.spec, coll)

    def list(self, coll: str) -> list[dict]:
        key = self._key(coll)["key"]
        return [json.loads(json.dumps(r)) for r in reversed(self.rows) if r["collection"] == key]

    def add(self, coll: str, values: dict) -> dict:
        from life.tools.appkit import spec as app_spec

        c = self._key(coll)
        if c["single"]:
            return self.set_single(coll, values)
        now = datetime.now().isoformat(timespec="seconds")
        row = {"id": max([r["id"] for r in self.rows] or [0]) + 1, "collection": c["key"],
               "values": app_spec.clean_record(self.spec, c["key"], values), "created_at": now, "updated_at": now}
        self.rows.append(row)
        self.written += 1
        return json.loads(json.dumps(row))

    def update(self, record: dict, values: dict) -> dict:
        from life.tools.appkit import spec as app_spec

        row = next((r for r in self.rows if r["id"] == record["id"]), None)
        if row is None:
            raise ToolkitError("기록을 찾지 못했어요.")
        merged = {**row["values"], **{k: v for k, v in values.items() if v is not None}}
        for k, v in values.items():
            if v is None:
                merged.pop(k, None)
        row["values"] = app_spec.clean_record(self.spec, row["collection"], merged)
        row["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.written += 1
        return json.loads(json.dumps(row))

    def remove(self, record_id: int) -> None:
        self.rows = [r for r in self.rows if r["id"] != record_id]
        self.written += 1

    def set_single(self, coll: str, values: dict) -> dict:
        c = self._key(coll)
        existing = next((r for r in self.rows if r["collection"] == c["key"]), None)
        if existing is None:
            from life.tools.appkit import spec as app_spec

            now = datetime.now().isoformat(timespec="seconds")
            existing = {"id": max([r["id"] for r in self.rows] or [0]) + 1, "collection": c["key"],
                        "values": app_spec.clean_record(self.spec, c["key"], values), "created_at": now,
                        "updated_at": now}
            self.rows.append(existing)
            self.written += 1
            return json.loads(json.dumps(existing))
        return self.update(existing, values)

    def close(self) -> None:
        pass

    def dump(self) -> dict:
        out: dict[str, list] = {}
        for r in self.rows:
            out.setdefault(r["collection"], []).append(r["values"])
        return out
