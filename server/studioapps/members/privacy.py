"""A member's own data: a copy of it, and deleting it."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import access, billing, deliveries
from .config import Place
from .db import now, transaction

_PARTS = {
    "access": "SELECT p.name AS product, g.source, g.starts_at, g.ends_at, g.enabled, g.removed_at FROM grants g"
    " JOIN products p ON p.id = g.product_id WHERE g.member_id = ?",
    "payments": "SELECT p.name AS product, o.amount, o.currency, o.status, o.refunded, o.created_at FROM orders o"
    " JOIN products p ON p.id = o.product_id WHERE o.member_id = ?",
    "subscriptions": "SELECT p.name AS product, s.status, s.paid_until, s.payments, s.of_payments FROM subscriptions s"
    " JOIN products p ON p.id = s.product_id WHERE s.member_id = ?",
    "downloads": "SELECT f.title AS file, d.at FROM downloads d LEFT JOIN files f ON f.id = d.file_id WHERE d.member_id = ?",
    "lessons_done": "SELECT l.title AS lesson, d.at FROM step_done d JOIN steps s ON s.id = d.step_id"
    " JOIN lessons l ON l.id = s.lesson_id WHERE d.member_id = ?",
    "questions": "SELECT l.title AS lesson, q.body, q.created_at FROM questions q JOIN lessons l ON l.id = q.lesson_id"
    " WHERE q.member_id = ?",
    "sessions_attended": "SELECT s.title, o.starts_at FROM attendance a JOIN occurrences o ON o.id = a.occurrence_id"
    " JOIN series s ON s.id = o.series_id WHERE a.member_id = ?",
    "certificates": "SELECT id, name, course, issued_at, revoked_at FROM certificates WHERE member_id = ?",
    "made_for_you": "SELECT title, order_ref, created_at, gone_at FROM deliveries WHERE member_id = ?",
}


def export(conn: sqlite3.Connection, member_id: str) -> dict[str, Any]:
    """Everything kept about a member. (Staff's own notes aren't given to the member.)"""
    m = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    you = {k: m[k] for k in ("email", "name", "timezone", "look", "created_at", "last_seen_at")}
    return {"you": you} | {part: [dict(r) for r in conn.execute(sql, (member_id,))] for part, sql in _PARTS.items()}


_FORGET = ("member_codes", "member_links", "member_sessions", "grants", "grant_events", "downloads", "step_done", "lesson_seen",
           "questions", "reminders", "attendance", "dismissals", "certificates", "deliveries", "paypal_sales")  # fmt: skip


def erase(conn: sqlite3.Connection, where: Place, member_id: str) -> None:
    """Delete a member. Payments stay, because a business must keep its books, but with nothing that
    says whose they were. Anything still being charged for is stopped."""
    m = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    for d in conn.execute("SELECT * FROM deliveries WHERE member_id = ?", (member_id,)).fetchall():
        with transaction(conn):
            deliveries._drop(conn, where, d["file_id"])
    with transaction(conn):
        for r in conn.execute("SELECT product_id FROM subscriptions WHERE member_id = ?", (member_id,)).fetchall():
            billing.stop_charging(conn, member_id, r["product_id"])
        for product_id in access.live_products(conn, member_id):
            from . import events

            events.membership(conn, "member.left", member_id, product_id)
        for table in _FORGET:
            conn.execute(f"DELETE FROM {table} WHERE member_id = ?", (member_id,))
        conn.execute("DELETE FROM files WHERE member_id = ?", (member_id,))
        conn.execute("DELETE FROM audit_log WHERE entity = 'member' AND entity_id = ?", (member_id,))
        conn.execute("DELETE FROM mail_queue WHERE json_extract(message, '$.to') = ?", (m["email"],))
        conn.execute("DELETE FROM throttle WHERE key LIKE '%:' || ?", (m["email"],))
        conn.execute(
            "UPDATE members SET email = ?, name = 'Former member', timezone = '', notes = '', stripe_customer = '',"
            " calendar_token = '', last_seen_at = NULL, deleted_at = ? WHERE id = ?",
            (f"deleted-{member_id.lower()}@invalid", now(), member_id),
        )
