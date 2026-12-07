"""StudioHub's search everywhere (contract 2, design §7.4): members and products."""

from __future__ import annotations

import sqlite3
from typing import Any


def for_hub(conn: sqlite3.Connection, q: str, prefix: str, limit: int) -> list[dict[str, Any]]:
    words = q.strip()
    if len(words) < 2:
        return []
    safe = words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{safe}%"
    found = [
        {
            "type": "member",
            "kind": "member",
            "title": r["name"] or r["email"],
            "subtitle": f"Member · {r['email']}",
            "link": f"{prefix}/members/{r['id']}",
        }
        for r in conn.execute(
            "SELECT id, name, email FROM members WHERE deleted_at IS NULL AND (name LIKE ? ESCAPE '\\' OR email LIKE ? ESCAPE '\\')"
            " ORDER BY name LIMIT ?",
            (like, like, limit),
        )
    ]
    found += [
        {
            "type": "product",
            "kind": "product",
            "title": r["name"],
            "subtitle": "Product",
            "link": f"{prefix}/products/{r['id']}",
        }
        for r in conn.execute(
            "SELECT id, name FROM products WHERE name LIKE ? ESCAPE '\\' ORDER BY name LIMIT ?", (like, limit)
        )
    ]
    return found[:limit]
