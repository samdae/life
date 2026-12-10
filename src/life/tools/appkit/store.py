"""Reading and writing an app's records through its spec.

Every write from anywhere (the app's screen through the bridge, the basic screen, the chat, the
starter records of a build) comes through here, so every value in life's database fits the
fields of its collection. Values of fields a spec no longer has are kept on update: an undo can
bring the field back.

docs/impl/22-tools-appkit.md "Spec and records"."""

from __future__ import annotations

from typing import Any

from life.tools.appkit.spec import SpecError, clean_record, clean_seed, collection
from life.tools.appkit import repo as app_repo


def record_view(record: dict) -> dict:
    """A record as the bridge and the API give it."""
    return {"id": record["id"], "collection": record.get("collection") or "main",
            "values": record.get("values") or {}, "created_at": record["created_at"],
            "updated_at": record["updated_at"]}


def add(conn, app: dict, collection_key: Any, values: Any) -> dict:
    coll = collection(app["spec"], collection_key)
    if coll["single"]:
        return set_single(conn, app, coll["key"], values)
    clean = clean_record(app["spec"], coll["key"], values)
    return record_view(app_repo.get_record(conn, app_repo.add_record(conn, app["id"], clean, coll["key"])))


def update(conn, app: dict, record: dict, changes: Any, *, merge: bool) -> dict:
    """Change a record. With `merge`, only the given fields change and a None empties a field."""
    if not isinstance(changes, dict):
        raise SpecError("기록 내용이 올바르지 않아요.")
    coll_key = record.get("collection") or "main"
    coll = collection(app["spec"], coll_key)
    own = {f["key"] for f in coll["fields"]}
    old = record.get("values") or {}
    if merge:
        values = {k: v for k, v in old.items() if k in own}
        for k, v in changes.items():
            if v is None:
                values.pop(k, None)
            else:
                values[k] = v
    else:
        values = changes
    clean = clean_record(app["spec"], coll_key, values)
    kept = {k: v for k, v in old.items() if k not in own}
    app_repo.update_record(conn, record["id"], {**kept, **clean})
    return record_view(app_repo.get_record(conn, record["id"]))


def get_single(conn, app: dict, collection_key: Any) -> dict | None:
    coll = collection(app["spec"], collection_key)
    rows = app_repo.list_records(conn, app["id"], coll["key"])
    return rows[0] if rows else None


def set_single(conn, app: dict, collection_key: Any, changes: Any) -> dict:
    """Merge changes into the one record of a single collection, making it when there is none."""
    coll = collection(app["spec"], collection_key)
    if not coll["single"]:
        raise SpecError(f"'{coll['label']}'은(는) 여러 건 기록 묶음이에요.")
    current = get_single(conn, app, coll["key"])
    if current is not None:
        return update(conn, app, current, changes, merge=True)
    if not isinstance(changes, dict):
        raise SpecError("기록 내용이 올바르지 않아요.")
    clean = clean_record(app["spec"], coll["key"], {k: v for k, v in changes.items() if v is not None})
    return record_view(app_repo.get_record(conn, app_repo.add_record(conn, app["id"], clean, coll["key"])))


def add_seed(conn, app_id: int, seed: Any) -> int:
    """Starter records of a build (already shown to the owner). Returns how many went in."""
    app = app_repo.get_app(conn, app_id)
    if app is None:
        return 0
    n = 0
    for item in clean_seed(app["spec"], seed):
        try:
            add(conn, app, item["collection"], item["values"])
            n += 1
        except SpecError:
            continue
    return n
