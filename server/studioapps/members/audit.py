"""The audit trail: who changed what, and when. Written inside the same transaction as the
change itself, so the record and the change always agree."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .auth import Principal
from .db import now
from .ids import new_id


def actor_name(who: Principal) -> str:
    if who.kind == "automation":
        return f"by automation: {who.name}"  # a StudioHub automation (hubactions.py)
    return who.name if who.kind == "user" else f"API key “{who.name}”"


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[Any]]:
    """Fields whose value changed, as {field: [before, after]}."""
    return {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}


def record(
    conn: sqlite3.Connection,
    who: Principal | None,
    entity: str,
    entity_id: str,
    action: str,
    changes: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log (id, entity, entity_id, action, changes, user_id, user_name, at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            new_id("audit"),
            entity,
            entity_id,
            action,
            json.dumps(changes or {}, default=str),
            who.id if who else None,
            actor_name(who) if who else "Members",
            now(),
        ),
    )


def history(conn: sqlite3.Connection, entity: str, entity_id: str, limit: int = 200) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM audit_log WHERE entity = ? AND entity_id = ? ORDER BY at DESC, id DESC LIMIT ?",
        (entity, entity_id, limit),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "action": r["action"],
            "changes": json.loads(r["changes"]),
            "user_id": r["user_id"],
            "user_name": r["user_name"],
            "at": r["at"],
        }
        for r in rows
    ]
