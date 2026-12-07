"""Telling other apps what happened.

`emit()` is called inside the transaction that makes a change, so an event is saved with its change
or not at all. Behind StudioHub it goes to the hub, for its activity feed and automations
(hubevents.py). Either way it also goes to any webhooks in Settings: a signed POST, tried again with
growing gaps for a day. X-Studio-Signature is t=<unix time>,v1=<HMAC-SHA256 of "<t>.<body>">.

An accounting app that answers a sale with {"invoice_url": "https://…"} gets that address shown to
the member as their tax invoice.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from . import access, hubevents, netguard
from .config import Settings
from .db import connect, now, transaction
from .eventlist import EVENTS
from .ids import new_id
from .worker import JOBS, Job

log = logging.getLogger("members.webhooks")

BACKOFF = [60, 300, 900, 3600, 6 * 3600, 12 * 3600]

__all__ = ["EVENTS", "emit"]

# Tests replace this to answer for other apps.
transport: httpx.BaseTransport | None = None


def emit(conn: sqlite3.Connection, kind: str, data: dict[str, Any], link: str = "") -> None:
    """Call inside the transaction that makes the change."""
    hubevents.queue(conn, kind, data, link)
    for hook in conn.execute("SELECT * FROM webhooks WHERE active = 1").fetchall():
        wanted = json.loads(hook["events"])
        if "*" in wanted or kind in wanted:
            post(conn, hook["url"], hook["secret"], kind, data, hook["id"], (data.get("order") or {}).get("id"))


def post(
    conn: sqlite3.Connection, url: str, secret: str, kind: str, data: dict[str, Any],
    webhook_id: str | None = None, order_id: str | None = None,
) -> None:  # fmt: skip
    payload = json.dumps({"id": new_id("event"), "type": kind, "occurred_at": now(), "data": data}, default=str)
    conn.execute(
        "INSERT INTO outgoing (id, webhook_id, url, secret, event, payload, order_id, next_attempt_at, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            new_id("delivery"),
            webhook_id,
            url,
            secret,
            kind,
            payload,
            order_id if kind == "sale.paid" else None,
            now(),
            now(),
        ),
    )


def new_secret() -> str:
    return f"mbs_{secrets.token_urlsafe(32)}"


def person(conn: sqlite3.Connection, member_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id, email, name FROM members WHERE id = ?", (member_id,)).fetchone()
    return {"email": row["email"], "name": row["name"] or row["email"], "member_id": row["id"]}


def product(conn: sqlite3.Connection, product_id: str) -> dict[str, Any]:
    return dict(conn.execute("SELECT id, name, slug, type FROM products WHERE id = ?", (product_id,)).fetchone())


def membership(conn: sqlite3.Connection, kind: str, member_id: str, product_id: str) -> None:
    """Call inside a transaction: someone's got a product, or no longer has it."""
    emit(conn, kind, {"person": person(conn, member_id), "product": product(conn, product_id)}, f"/members/{member_id}")


def sign(secret: str, body: bytes, at: int | None = None) -> str:
    t = at or int(time.time())
    return f"t={t},v1={hmac.new(secret.encode(), f'{t}.'.encode() + body, hashlib.sha256).hexdigest()}"


def deliver(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        "SELECT * FROM outgoing WHERE status = 'waiting' AND next_attempt_at <= ? ORDER BY id LIMIT 50", (now(),)
    ).fetchall()
    sent = 0
    for row in rows:
        error, answer = _try(row)
        with transaction(conn):
            if not error:
                conn.execute(
                    "UPDATE outgoing SET status = 'sent', attempts = attempts + 1, last_error = '' WHERE id = ?",
                    (row["id"],),
                )
                sent += 1
                invoice = answer.get("invoice_url")
                if (
                    row["order_id"]
                    and isinstance(invoice, str)
                    and invoice.startswith("https://")
                    and len(invoice) < 1000
                ):
                    conn.execute("UPDATE orders SET invoice_url = ? WHERE id = ?", (invoice, row["order_id"]))
                continue
            done = row["attempts"] >= len(BACKOFF)
            later = access.iso(datetime.now(UTC) + timedelta(seconds=BACKOFF[min(row["attempts"], len(BACKOFF) - 1)]))
            conn.execute(
                "UPDATE outgoing SET status = ?, attempts = attempts + 1, last_error = ?, next_attempt_at = ? WHERE id = ?",
                ("failed" if done else "waiting", error[:300], later, row["id"]),
            )
    conn.execute("DELETE FROM outgoing WHERE created_at < ?", (access.utc_in(days=-30),))
    return sent


def _try(row: sqlite3.Row) -> tuple[str, dict[str, Any]]:
    body = row["payload"].encode()
    headers = {"Content-Type": "application/json", "User-Agent": "Members-Webhooks/1", "X-Studio-Event": row["event"],
               "X-Studio-Signature": sign(row["secret"], body)}  # fmt: skip
    try:
        if transport is None:
            netguard.check_resolved(row["url"])
        with httpx.Client(transport=transport, timeout=10, follow_redirects=False) as client:
            r = client.post(row["url"], content=body, headers=headers)
        if r.status_code >= 300:
            return f"It answered with error {r.status_code}", {}
        try:
            answer = r.json() if len(r.content) < 100_000 else {}
        except ValueError:
            answer = {}
        return "", answer if isinstance(answer, dict) else {}
    except netguard.BlockedAddress:
        return "It's a private address, which can't be used", {}
    except httpx.HTTPError as exc:
        return f"It couldn't be reached ({type(exc).__name__})", {}


def run(settings: Settings) -> None:
    for where, _ in access.each_account(settings):
        conn = connect(where.database_path)
        try:
            deliver(conn)
        finally:
            conn.close()


JOBS.append(Job("webhooks", 10, run))
