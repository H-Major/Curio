"""Shared primitives for short, serialized policy and identity decisions."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from starlette.types import Scope

from db import Fault, require, uid

if TYPE_CHECKING:
    from entry import Site


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: str
    session_id: str
    role: Literal["admin", "user", "demo"]
    auth_epoch: int
    task_epoch: int
    access_epoch: int
    site: "Site"

    @property
    def permissions(self) -> list[str]:
        result = ["workspace"]
        if self.role == "admin":
            result.extend(
                (
                    "users.manage",
                    "policy.manage",
                    "harness.manage",
                    "audit.read",
                    "demo.manage",
                )
            )
            if self.site.entry == "local":
                result.append("host.manage")
        if self.role == "demo":
            result.append("demo.preview")
        return result


@dataclass(frozen=True, slots=True)
class Revocation:
    """Only forced changes cancel work. Session/entry revocation closes deliveries."""

    reason: str
    user_id: str | None = None
    session_id: str | None = None
    ordinary: bool = False
    sites: frozenset[str] = frozenset()
    harness_id: str | None = None
    endpoint_id: str | None = None
    connection_id: str | None = None
    cancel_work: bool = False
    demo_grant: str | None = None


def stamp(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def optional_time(timestamp: float | None) -> str | None:
    return None if timestamp is None else stamp(timestamp)


def revision(value: str | None) -> int:
    require(value is not None, "PRECONDITION_REQUIRED", 428)
    if not value or not re.fullmatch(r'"[1-9][0-9]{0,18}"', value):
        raise Fault("VALIDATION_ERROR", 422)
    return int(value[1:-1])


def policy(db: sqlite3.Connection) -> sqlite3.Row:
    result = db.execute("SELECT * FROM system_policy WHERE id=1").fetchone()
    require(result is not None, "SERVICE_UNAVAILABLE", 503)
    return result


def user(db: sqlite3.Connection, identifier: str) -> sqlite3.Row:
    result = db.execute("SELECT * FROM users WHERE id=?", (identifier,)).fetchone()
    require(result is not None, "NOT_FOUND", 404)
    return result


def audit(
    db: sqlite3.Connection,
    scope: Scope,
    when: float,
    event: str,
    *,
    target: str | None = None,
    actor: str | None = None,
    result: str = "ok",
):
    # Values come only from server-side names, IDs and error codes, never raw URLs.
    who = scope.get("curio.principal")
    db.execute(
        """INSERT INTO audit_events(id,created_at,event,result,actor_id,target_id,request_id)
           VALUES(?,?,?,?,?,?,?)""",
        (
            uid(),
            when,
            event,
            result,
            actor or (who.user_id if who else None),
            target,
            scope["curio.request_id"],
        ),
    )


def revoke_user(db: sqlite3.Connection, target: str, now: float, reason: str):
    db.execute(
        "UPDATE users SET auth_epoch=auth_epoch+1,task_epoch=task_epoch+1 WHERE id=?",
        (target,),
    )
    db.execute(
        "UPDATE web_sessions SET revoked_at=?,revoke_reason=? WHERE user_id=? AND revoked_at IS NULL",
        (now, reason, target),
    )
    db.execute(
        "UPDATE recovery_codes SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL AND used_at IS NULL",
        (now, target),
    )
