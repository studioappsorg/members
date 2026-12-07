"""What happened, for anyone else who should know."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import hubevents


def emit(conn: sqlite3.Connection, kind: str, data: dict[str, Any], link: str = "") -> None:
    """Call inside the transaction that makes the change."""
    hubevents.queue(conn, kind, data, link)


def person(conn: sqlite3.Connection, member_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id, email, name FROM members WHERE id = ?", (member_id,)).fetchone()
    return {"email": row["email"], "name": row["name"] or row["email"], "member_id": row["id"]}


def product(conn: sqlite3.Connection, product_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id, name, slug, type FROM products WHERE id = ?", (product_id,)).fetchone()
    return dict(row)
