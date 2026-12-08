"""What needs someone's attention, for StudioHub's left panel (contract 2, design §7.3)."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import access


def attention(conn: sqlite3.Connection, user_id: str | None, owner: bool, prefix: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(key: str, count: int, one: str, many: str, link: str, level: str = "normal") -> None:
        if count:
            text = one if count == 1 else many.format(count)
            items.append({"key": key, "text": text, "count": count, "link": prefix + link, "level": level})

    asked = conn.execute("SELECT COUNT(*) FROM questions WHERE answered = 0").fetchone()[0]
    add("questions", asked, "1 question from a lesson", "{} questions from lessons", "/content?tab=questions")
    wanted, one_member = conn.execute(
        "SELECT COUNT(*), MIN(member_id) FROM deliveries WHERE asked_at < ?", (access.utc_in(days=-1),)
    ).fetchone()
    add(
        "copies",
        wanted,
        "1 member is waiting for a new copy of a report",
        "{} members are waiting for new copies",
        f"/members/{one_member}?tab=reports" if wanted == 1 else "/members",
    )
    unpaid, one_member = conn.execute(
        "SELECT COUNT(*), MIN(member_id) FROM subscriptions WHERE status = 'problem'"
    ).fetchone()
    link = f"/members/{one_member}" if unpaid == 1 else "/dashboard"
    add("renewals", unpaid, "1 membership renewal failed", "{} membership renewals failed", link)
    checking = conn.execute("SELECT COUNT(*) FROM paypal_sales WHERE status = 'pending'").fetchone()[0]
    add(
        "paypal",
        checking,
        "1 PayPal payment is on hold. Look in PayPal",
        "{} PayPal payments are on hold. Look in PayPal",
        "/dashboard",
    )
    if owner:
        stuck = conn.execute("SELECT COUNT(*) FROM outgoing WHERE status = 'failed'").fetchone()[0]
        add(
            "webhooks",
            stuck,
            "1 webhook couldn't be delivered",
            "{} webhooks couldn't be delivered",
            "/settings?tab=webhooks",
        )
        stop = conn.execute("SELECT COUNT(*) FROM subscriptions WHERE must_cancel = 1").fetchone()[0]
        add("charging", stop, "Stripe hasn't been told to stop a payment yet", "Stripe hasn't been told to stop {} payments yet",
            "/settings?tab=payments", "urgent")  # fmt: skip
        failed = conn.execute("SELECT COUNT(*) FROM mail_queue WHERE status = 'failed'").fetchone()[0]
        add("email-failed", failed, "1 email to a member couldn't be sent", "{} emails to members couldn't be sent",
            "/settings?tab=email", "urgent")  # fmt: skip
    return items
