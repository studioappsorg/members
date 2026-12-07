"""What needs someone's attention, for StudioHub's left panel (contract 2, design §7.3)."""

from __future__ import annotations

import sqlite3
from typing import Any


def attention(conn: sqlite3.Connection, user_id: str | None, owner: bool, prefix: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(key: str, count: int, one: str, many: str, link: str, level: str = "normal") -> None:
        if count:
            text = one if count == 1 else many.format(count)
            items.append({"key": key, "text": text, "count": count, "link": prefix + link, "level": level})

    if owner:
        failed = conn.execute("SELECT COUNT(*) FROM mail_queue WHERE status = 'failed'").fetchone()[0]
        add("email-failed", failed, "1 email to a member couldn't be sent", "{} emails to members couldn't be sent",
            "/settings", "urgent")  # fmt: skip
    return items
