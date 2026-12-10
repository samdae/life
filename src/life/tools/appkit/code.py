"""An app's server code and its outside accounts.

The code is one Python module per app, `<life home>/apps/<id>/app.py` (the one before it in
`app.prev.py`), with the app's own `files/`, `state/` and `logs/`. Accounts are kept per family
member: `<life home>/secrets/members/<member>/apps/<app>/<account>.json`. Their values never leave
this module except to the app's code (life.tools.toolkit.Ctx.account): no page, log, prompt or chat
shows them.

docs/impl/22-tools-appkit.md "Server code"."""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path
from typing import Any

from life.core import config

MAX_CODE_CHARS = 120_000
MAX_ACCOUNT_VALUE = 500


def apps_root() -> Path:
    path = config.home() / "apps"
    path.mkdir(parents=True, exist_ok=True)
    return path


def app_dir(app_id: int, *, make: bool = True) -> Path:
    """The app's folder; made, with its files/, state/ and logs/, unless make is False."""
    path = apps_root() / str(int(app_id))
    if make:
        for sub in ("files", "state", "logs"):
            (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def code_path(app_id: int) -> Path:
    return app_dir(app_id) / "app.py"


def read_code(app_id: int) -> str | None:
    path = app_dir(app_id, make=False) / "app.py"
    return path.read_text(encoding="utf-8") if path.exists() else None


def write_code(app_id: int, code: str) -> None:
    """Write the app's code; the one before it stays as app.prev.py (one step back)."""
    if not isinstance(code, str) or not code.strip() or len(code) > MAX_CODE_CHARS:
        raise ValueError("앱 코드가 올바르지 않아요.")
    path = code_path(app_id)
    if path.exists():
        prev = path.with_name("app.prev.py")
        prev.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(code, encoding="utf-8")


def undo_code(app_id: int) -> bool:
    """Swap app.py and app.prev.py. False when there is no step back."""
    path = code_path(app_id)
    prev = path.with_name("app.prev.py")
    if not prev.exists():
        return False
    now = path.read_text(encoding="utf-8") if path.exists() else None
    path.write_text(prev.read_text(encoding="utf-8"), encoding="utf-8")
    if now is None:
        prev.unlink()
    else:
        prev.write_text(now, encoding="utf-8")
    return True


# --- accounts --------------------------------------------------------------------------------------


def _account_path(member_id: int, app_id: int, key: str) -> Path:
    if not key.replace("_", "").isalnum():
        raise ValueError("계정 이름이 올바르지 않아요.")
    return config.secrets_dir() / "members" / str(int(member_id)) / "apps" / str(int(app_id)) / f"{key}.json"


def account_filled(member_id: int, app_id: int, key: str) -> bool:
    return _account_path(member_id, app_id, key).exists()


def read_account(member_id: int, app_id: int, key: str) -> dict | None:
    path = _account_path(member_id, app_id, key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def write_account(member_id: int, app_id: int, account: dict, values: Any) -> None:
    """Keep the member's values for one account of the spec (only its fields, all of them filled)."""
    if not isinstance(values, dict):
        raise ValueError("계정 값이 올바르지 않아요.")
    clean = {}
    for field in account["fields"]:
        value = values.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_ACCOUNT_VALUE:
            raise ValueError("계정의 칸을 모두 채워 주세요.")
        clean[field] = value.strip() if field != "password" else value
    path = _account_path(member_id, app_id, account["key"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def delete_account(member_id: int, app_id: int, key: str) -> bool:
    path = _account_path(member_id, app_id, key)
    if not path.exists():
        return False
    path.unlink()
    return True


def accounts_view(member_id: int, app: dict) -> list[dict]:
    """The spec's accounts and whether the member filled them (never the values)."""
    return [{"key": a["key"], "label": a["label"], "fields": a["fields"],
             "filled": account_filled(member_id, app["id"], a["key"])}
            for a in app["spec"].get("accounts") or []]


# --- an app that is removed for good -----------------------------------------------------------------


def _remove_tree(path: Path) -> bool:
    """Remove a folder and all in it (a read-only file is made writable and tried once more). True when
    nothing of it is left."""

    def again(remove, target, _error) -> None:
        try:
            os.chmod(target, stat.S_IWRITE)
            remove(target)
        except OSError:
            pass

    if path.is_dir():
        shutil.rmtree(path, onexc=again)
    return not path.exists()


def account_dirs(app_id: int) -> list[Path]:
    """Where the family members' values for the app's accounts are (one folder per member who has any)."""
    members = config.secrets_dir() / "members"
    if not members.is_dir():
        return []
    return [path for member in sorted(members.iterdir())
            if (path := member / "apps" / str(int(app_id))).is_dir()]


def remove_all(app_id: int) -> bool:
    """Remove what an app keeps outside the database, for good: its folder (the code and the one before
    it, files, state, logs) and every member's values for its accounts. Nothing of another app is
    touched. True when nothing is left: a file some program holds open stays, and goes when life
    starts again (sweep)."""
    gone = [_remove_tree(path) for path in (app_dir(app_id, make=False), *account_dirs(app_id))]
    return all(gone)


def left_ids() -> set[int]:
    """The app ids that have something outside the database: a folder, or a member's account values."""
    folders = [apps_root()]
    members = config.secrets_dir() / "members"
    if members.is_dir():
        folders += [member / "apps" for member in members.iterdir()]
    return {int(path.name) for folder in folders if folder.is_dir()
            for path in folder.iterdir() if path.is_dir() and path.name.isdigit()}


def sweep(keep) -> list[int]:
    """Remove what is left of apps that are gone for good (a purge whose files some program held open
    then): the folder and the account values under every id that is not in `keep`, the ids of the apps
    there are. Returns the ids that are clean now."""
    return [app_id for app_id in sorted(left_ids() - set(keep)) if remove_all(app_id)]
