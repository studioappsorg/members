"""/api/v1/webhooks: other apps hear what happens (owners)."""

from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Response
from pydantic import Field

from .. import audit, events, netguard
from ..db import now, transaction
from ..deps import Db, OwnerKey, OwnerReadKey, WriteKey
from ..errors import ProblemError
from ..ids import new_id
from ..schemas import Strict
from .content import one

router = APIRouter(tags=["Webhooks"])


class WebhookIn(Strict):
    url: Annotated[str, Field(max_length=1000, pattern=r"^https?://\S+$")]
    events: Annotated[list[str], Field(min_length=1)] = ["*"]


class InvoiceIn(Strict):
    invoice_url: Annotated[str, Field(max_length=1000, pattern=r"^(https://\S+)?$")]


def view(conn: sqlite3.Connection, r: sqlite3.Row) -> dict[str, Any]:
    last = conn.execute(
        "SELECT status, last_error, created_at FROM outgoing WHERE webhook_id = ? ORDER BY id DESC", (r["id"],)
    ).fetchone()
    return {"id": r["id"], "url": r["url"], "events": json.loads(r["events"]), "last": dict(last) if last else None}


@router.get("/webhooks", summary="Webhooks, and the events there are")
def list_webhooks(conn: Db, _: OwnerReadKey) -> dict[str, Any]:
    rows = conn.execute("SELECT * FROM webhooks ORDER BY id").fetchall()
    return {"data": [view(conn, r) for r in rows], "events": list(events.EVENTS)}


@router.post("/webhooks", status_code=201, summary="Add a webhook (its secret is shown once)")
def add(body: WebhookIn, conn: Db, who: OwnerKey) -> dict[str, Any]:
    unknown = set(body.events) - {"*", *events.EVENTS}
    if unknown:
        raise ProblemError(422, "no-event", "There's no such event", ", ".join(sorted(unknown)))
    try:
        netguard.check_literal(body.url)
    except netguard.BlockedAddress as exc:
        raise ProblemError(422, "private-address", "That's a private address", "Use one on the internet.") from exc
    with transaction(conn):
        id_, secret = new_id("webhook"), events.new_secret()
        conn.execute(
            "INSERT INTO webhooks (id, url, events, secret, created_at) VALUES (?, ?, ?, ?, ?)",
            (id_, body.url, json.dumps(body.events), secret, now()),
        )
        audit.record(conn, who, "webhook", id_, "created", {"url": body.url})
    return {**view(conn, one(conn, "webhooks", "Webhook", id_)), "secret": secret}


@router.delete("/webhooks/{webhook_id}", status_code=204, summary="Remove a webhook")
def remove(webhook_id: str, conn: Db, who: OwnerKey) -> Response:
    with transaction(conn):
        one(conn, "webhooks", "Webhook", webhook_id)
        conn.execute("DELETE FROM webhooks WHERE id = ?", (webhook_id,))
        audit.record(conn, who, "webhook", webhook_id, "removed")
    return Response(status_code=204)


@router.put("/orders/{order_id}/invoice", status_code=204, summary="Link a payment's tax invoice")
def link_invoice(order_id: str, body: InvoiceIn, conn: Db, _: WriteKey) -> Response:
    """For an accounting app that makes the invoice later, rather than in answer to the sale."""
    with transaction(conn):
        one(conn, "orders", "Order", order_id)
        conn.execute("UPDATE orders SET invoice_url = ? WHERE id = ?", (body.invoice_url, order_id))
    return Response(status_code=204)
