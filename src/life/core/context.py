"""Ctx: who is asking and with which connections. What the registry's providers and the actions take.

A page or API route makes one from its request (`Ctx.of(request, me, policy)`); a worker makes one
for a member (`Ctx.for_member(member_id)`) and closes it. The policy database is opened only when
something asks for it.

`address` is where a request came from, as the login counts wrong guesses (auth.client_address); it
is read from the request here and never from what a caller sends. None for a worker or a command.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from life.core import auth, config
from life.core.db import conn as db_conn


@dataclass
class Ctx:
    me: Any                                   # the member's connection (their own file, the family's attached)
    member_id: int
    is_admin: bool = False
    today: date = field(default_factory=config.today_local)
    address: str | None = None                # where the request came from (Ctx.of); None outside a request
    _policy: sqlite3.Connection | None = None
    _owned: list = field(default_factory=list)  # connections this Ctx opened itself and closes

    @property
    def policy(self) -> sqlite3.Connection:
        """The policy database (the benefits' documents and items), opened on first use."""
        if self._policy is None:
            self._policy = db_conn.connect_policy()
            self._owned.append(self._policy)
        return self._policy

    @classmethod
    def of(cls, request, me, policy=None) -> "Ctx":
        """For a logged-in request: the connections its route already holds."""
        member = request.state.member
        return cls(me=me, member_id=member["id"], is_admin=bool(member.get("is_admin")),
                   address=auth.client_address(request), _policy=policy)

    @classmethod
    def for_member(cls, member_id: int, *, is_admin: bool = False) -> "Ctx":
        """For a worker or a command: opens the member's connection. Call close() when done."""
        me = db_conn.connect_member(member_id)
        return cls(me=me, member_id=member_id, is_admin=is_admin, _owned=[me])

    def close(self) -> None:
        for conn in self._owned:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        self._owned.clear()

    def __enter__(self) -> "Ctx":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
