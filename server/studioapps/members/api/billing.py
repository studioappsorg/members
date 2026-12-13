"""/api/v1/orders, /dashboard, /settings/stripe, /settings/paypal and packs."""

from __future__ import annotations

import sqlite3
from datetime import datetime, time
from typing import Annotated, Any

from fastapi import APIRouter, Request
from pydantic import Field

from .. import access, audit, billing, clock, home, paypal
from ..db import now, transaction
from ..deps import Db, MainDb, OwnerKey, OwnerReadKey, Paging, ReadKey, WriteKey, place_of
from ..errors import ProblemError
from ..schemas import Strict
from .content import one
from .products import get_product
from .settings import put_group

router = APIRouter(tags=["Payments"])


def order_view(r: sqlite3.Row) -> dict[str, Any]:
    keep = (
        "id",
        "member_id",
        "product_id",
        "amount",
        "currency",
        "status",
        "refunded",
        "invoice_url",
        "created_at",
        "provider",
    )
    return {
        **{k: r[k] for k in keep}, "product": r["product"], "member": r["member_name"] or r["email"],
        "can_refund": r["status"] in ("paid", "part_refunded") and bool(r["payment_intent"]),
    }  # fmt: skip


ORDERS = (
    "SELECT o.*, p.name AS product, m.name AS member_name, m.email FROM orders o"
    " JOIN products p ON p.id = o.product_id JOIN members m ON m.id = o.member_id"
)


class RefundIn(Strict):
    keep_included: bool = False


@router.get("/orders", summary="Payments, newest first")
def list_orders(conn: Db, _: ReadKey, page: Paging, member: str = "") -> dict[str, Any]:
    rows = conn.execute(
        f"{ORDERS} WHERE (? = '' OR o.member_id = ?) AND (? = '' OR o.id < ?) ORDER BY o.id DESC LIMIT ?",
        (member, member, page.after or "", page.after or "", page.limit + 1),
    ).fetchall()
    return page.result([order_view(r) for r in rows])


@router.post("/orders/{order_id}/refund", summary="Give a payment back")
def refund(order_id: str, body: RefundIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    billing.refund(conn, one(conn, "orders", "Order", order_id), body.keep_included)
    with transaction(conn):
        audit.record(conn, who, "order", order_id, "refunded", body.model_dump())
    return order_view(conn.execute(f"{ORDERS} WHERE o.id = ?", (order_id,)).fetchone())


def month_start(conn: sqlite3.Connection) -> str:
    return access.iso(datetime.combine(clock.today(conn).replace(day=1), time(0), tzinfo=clock.zone(conn)))


@router.get("/dashboard", summary="How things are going")
def dashboard(conn: Db, who: ReadKey) -> dict[str, Any]:
    start = month_start(conn)
    revenue = [
        dict(r)
        for r in conn.execute(
            "SELECT currency, SUM(amount - refunded) AS amount FROM orders WHERE created_at >= ? GROUP BY currency"
            " ORDER BY amount DESC",
            (start,),
        )
    ]
    recent = conn.execute(f"{ORDERS} ORDER BY o.id DESC LIMIT 8").fetchall()
    return {
        "revenue": revenue,
        "members": conn.execute("SELECT COUNT(*) FROM members WHERE deleted_at IS NULL").fetchone()[0],
        "new_members": conn.execute(
            "SELECT COUNT(*) FROM members WHERE deleted_at IS NULL AND created_at >= ?", (start,)
        ).fetchone()[0],
        "problems": conn.execute("SELECT COUNT(*) FROM subscriptions WHERE status = 'problem'").fetchone()[0],
        "orders": [order_view(r) for r in recent],
        "attention": home.attention(conn, who.id, who.is_owner, ""),
        "coming": [
            dict(r)
            for r in conn.execute(
                "SELECT o.id, o.series_id, o.starts_at, s.title FROM occurrences o JOIN series s ON s.id = o.series_id"
                " WHERE o.cancelled = 0 AND o.ends_at > ? ORDER BY o.starts_at LIMIT 3",
                (now(),),
            )
        ],
        "steps": [
            {"key": "product", "done": bool(conn.execute("SELECT 1 FROM products WHERE status = 'live'").fetchone())},
            {"key": "stripe", "done": billing.ready(conn) or paypal.ready(conn)},
            {"key": "sale", "done": bool(conn.execute("SELECT 1 FROM orders").fetchone())},
        ],
    }


# ---------------------------------------------------------------------------
# Packs


class Included(Strict):
    included_id: str
    days: Annotated[int, Field(ge=1, le=3650)] | None = None
    months: Annotated[int, Field(ge=1, le=120)] | None = None
    from_date: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")] | None = None
    to_date: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")] | None = None


class IncludesIn(Strict):
    includes: Annotated[list[Included], Field(max_length=20)]


@router.get("/products/{product_id}/includes", summary="What comes with a product")
def read_includes(product_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT i.*, p.name FROM includes i JOIN products p ON p.id = i.included_id WHERE i.product_id = ?",
        (product_id,),
    )
    return {"data": [dict(r) for r in rows]}


@router.put("/products/{product_id}/includes", summary="Change what comes with a product")
def put_includes(product_id: str, body: IncludesIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        get_product(conn, product_id)
        conn.execute("DELETE FROM includes WHERE product_id = ?", (product_id,))
        for i in body.includes:
            get_product(conn, i.included_id)
            if i.included_id == product_id:
                raise ProblemError(422, "itself", "A product can't come with itself")
            conn.execute(
                "INSERT OR REPLACE INTO includes VALUES (?, ?, ?, ?, ?, ?)",
                (product_id, i.included_id, i.days, i.months, i.from_date, i.to_date),
            )
        audit.record(conn, who, "product", product_id, "pack changed")
    return read_includes(product_id, conn, who)


# ---------------------------------------------------------------------------
# Stripe (owners)


class KeyIn(Strict):
    secret_key: Annotated[str, Field(pattern=r"^(sk|rk)_(test|live)_\w+$")]


class StripeIn(Strict):
    webhook_secret: Annotated[str, Field(pattern=r"^whsec_\S+$")] | None = None
    grace_days: Annotated[int, Field(ge=0, le=30)] | None = None
    ask_terms: bool | None = None


def shown(request: Request, conn: sqlite3.Connection) -> dict[str, Any]:
    from ..portal import home_url

    s = billing.saved_settings(conn)
    return {
        "connected": bool(s.connected_id) if billing.platform_key() else bool(s.secret_key), "test_mode": "_test_" in (billing.platform_key() or s.secret_key), "business": s.business,
        "webhook_set": bool(s.webhook_secret or billing.platform_key()), "heard_at": s.heard_at, "grace_days": s.grace_days,
        "ask_terms": s.ask_terms, "version": billing.VERSION, "hosted": bool(billing.platform_key()), "can_charge": s.can_charge, "events": billing.HEARS,
        "webhook_url": f"{home_url(request.app.state.settings, place_of(request), own=False)}/stripe/webhook",
    }  # fmt: skip


@router.get("/settings/stripe", summary="Stripe settings (no keys)")
def read_stripe(request: Request, conn: Db, _: OwnerReadKey) -> dict[str, Any]:
    billing.refresh(conn)
    return shown(request, conn)


@router.post("/settings/stripe/connect", summary="Connect Stripe with a secret key")
def connect_stripe(body: KeyIn, request: Request, conn: Db, who: OwnerKey) -> dict[str, Any]:
    if billing.platform_key():
        raise ProblemError(409, "hosted", "Connect your Stripe account instead", "No keys are needed here.")
    made = billing.connect_key(conn, body.secret_key, shown(request, conn)["webhook_url"])
    with transaction(conn):
        put_group(conn, "stripe", made)
        audit.record(conn, who, "settings", "stripe", "connected")
    return shown(request, conn)


@router.patch("/settings/stripe", summary="Change Stripe settings")
def patch_stripe(body: StripeIn, request: Request, conn: Db, who: OwnerKey) -> dict[str, Any]:
    with transaction(conn):
        changes = {k: v for k, v in body.model_dump().items() if v is not None}
        put_group(conn, "stripe", billing.saved_settings(conn).model_copy(update=changes))
        audit.record(conn, who, "settings", "stripe", "changed")
    return shown(request, conn)


@router.post("/settings/stripe/onboard", summary="Hosted: connect the business's own Stripe account")
def onboard(request: Request, conn: Db, main: MainDb, who: OwnerKey) -> dict[str, Any]:
    if not billing.platform_key():
        raise ProblemError(409, "not-hosted", "Connect Stripe with a secret key here")
    where = place_of(request)
    url = billing.onboard(conn, main, where.account_id, f"{where.app_url}settings?tab=payments")
    with transaction(conn):
        audit.record(conn, who, "settings", "stripe", "connecting")
    return {"url": url}


# ---------------------------------------------------------------------------
# PayPal (owners)


class PayPalIn(Strict):
    client_id: Annotated[str, Field(min_length=20, max_length=200, pattern=r"^[\w-]+$")]
    secret: Annotated[str, Field(min_length=20, max_length=200, pattern=r"^[\w-]+$")]


def _paypal_hook(request: Request) -> str:
    from ..portal import home_url

    return f"{home_url(request.app.state.settings, place_of(request), own=False)}/paypal/webhook"


def paypal_shown(conn: sqlite3.Connection) -> dict[str, Any]:
    s = paypal.paypal_settings(conn)
    return {
        "connected": paypal.ready(conn),
        "test_mode": not s.live,
        "client_id": s.client_id,
        "webhook_set": bool(s.webhook_id),
        "heard_at": s.heard_at,
    }


@router.get("/settings/paypal", summary="PayPal settings (no secret)")
def read_paypal(conn: Db, _: OwnerReadKey) -> dict[str, Any]:
    return paypal_shown(conn)


@router.post("/settings/paypal/connect", summary="Connect PayPal with a Client ID and Secret")
def connect_paypal(body: PayPalIn, request: Request, conn: Db, who: OwnerKey) -> dict[str, Any]:
    made = paypal.connect_account(body.client_id, body.secret, _paypal_hook(request))
    with transaction(conn):
        put_group(conn, "paypal", made)
        audit.record(conn, who, "settings", "paypal", "connected")
    return paypal_shown(conn)


@router.delete("/settings/paypal", summary="Stop taking PayPal")
def disconnect_paypal(request: Request, conn: Db, who: OwnerKey) -> dict[str, Any]:
    with transaction(conn):
        put_group(conn, "paypal", paypal.PayPalSettings())
        audit.record(conn, who, "settings", "paypal", "disconnected")
    return paypal_shown(conn)
