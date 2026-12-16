"""Payments, through Stripe. (Paying once can also be through PayPal: see paypal.py.)

Stripe takes the money: Members sends people to its Checkout and Customer Portal and never sees a
card. What Stripe then reports (its webhooks) becomes access:

    paid once               a grant, for good or for so many days
    subscribed              a grant that runs to the end of what's been paid, plus a few days' grace
                            in case a renewal fails; each renewal moves it on
    a payment plan          the same, until the last payment; then it's for good and Stripe is told to stop
    refunded or disputed    the grant is removed, and what came with it

Reports can arrive twice, late or in the wrong order. Each is handled once (by its id), each payment
makes one order (by Stripe's reference), and whichever report of a new subscription arrives first
sets it up. Anything Stripe has to be told (stop charging) is written down first and tried until done.

Both the calls and the webhook use one fixed version of Stripe's API, so a change at Stripe's end
doesn't change what arrives here.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import httpx
from pydantic import Field

from . import access, clock, credits, events, portal
from .api.members import find_or_create
from .api.settings import get_group
from .config import Settings
from .db import connect, now, transaction
from .errors import ProblemError
from .ids import new_id
from .schemas import Strict
from .worker import JOBS, Job

log = logging.getLogger("members.billing")

API = "https://api.stripe.com/v1"
VERSION = "2024-06-20"
HEARS = [
    "checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid",
    "invoice.payment_failed", "customer.subscription.updated", "customer.subscription.deleted",
    "charge.refunded", "charge.dispute.created", "charge.dispute.closed",
]  # fmt: skip

# Tests replace this with a pretend Stripe.
transport: httpx.BaseTransport | None = None


class StripeSettings(Strict):
    secret_key: Annotated[str, Field(max_length=300, pattern=r"^((sk|rk)_(test|live)_\w+)?$")] = ""
    webhook_secret: Annotated[str, Field(max_length=200, pattern=r"^(whsec_\S+)?$")] = ""
    connected_id: str = ""
    """On the hosted service: the business's own Stripe account (Stripe Connect)."""
    can_charge: bool = False
    """On the hosted service: Stripe says it can take payments."""
    grace_days: Annotated[int, Field(ge=0, le=30)] = 3
    ask_terms: bool = False
    business: str = ""
    """The Stripe account's name, so an owner can see they've connected the right one."""
    heard_at: str = ""
    """When Stripe last reported something."""


def platform_key() -> str:
    """On the hosted service, where businesses connect their own Stripe accounts to the platform's
    (Stripe Connect) and paste no keys. Empty anywhere else."""
    return os.environ.get("MEMBERS_STRIPE_PLATFORM_KEY", "")


def saved_settings(conn: sqlite3.Connection) -> StripeSettings:
    result: StripeSettings = get_group(conn, "stripe", StripeSettings)
    return result


def stripe_settings(conn: sqlite3.Connection) -> StripeSettings:
    """What to call Stripe with."""
    s = saved_settings(conn)
    if platform_key():
        return s.model_copy(update={"secret_key": platform_key() if s.connected_id else "", "webhook_secret": ""})
    return s.model_copy(update={"connected_id": ""})


def ready(conn: sqlite3.Connection) -> bool:
    s = stripe_settings(conn)
    if platform_key():
        return bool(s.connected_id and s.can_charge)
    return bool(s.secret_key and s.webhook_secret)


def onboard(conn: sqlite3.Connection, main: sqlite3.Connection, account_id: str, back: str) -> str:
    """Hosted: where the business goes to connect (or finish connecting) its own Stripe account."""
    s = saved_settings(conn)
    platform = StripeSettings(secret_key=platform_key())
    try:
        connected = s.connected_id
        if not connected:
            connected = str(call(platform, "POST", "/accounts", {"type": "standard"}, f"account-{account_id}")["id"])
            with transaction(main):
                main.execute("INSERT OR REPLACE INTO stripe_accounts VALUES (?, ?)", (connected, account_id))
            with transaction(conn):
                _save(conn, s.model_copy(update={"connected_id": connected}))
        link = call(
            platform, "POST", "/account_links",
            {"account": connected, "type": "account_onboarding", "return_url": back, "refresh_url": back},
        )  # fmt: skip
    except StripeError as exc:
        raise ProblemError(502, "stripe", "Couldn't start connecting Stripe", str(exc)) from exc
    return str(link["url"])


def refresh(conn: sqlite3.Connection) -> None:
    """Hosted: ask Stripe whether the business's account can take payments yet."""
    s = saved_settings(conn)
    if not (platform_key() and s.connected_id):
        return
    try:
        who = call(StripeSettings(secret_key=platform_key()), "GET", f"/accounts/{s.connected_id}")
    except StripeError:
        return
    with transaction(conn):
        name = (who.get("business_profile") or {}).get("name") or s.business
        _save(conn, s.model_copy(update={"can_charge": bool(who.get("charges_enabled")), "business": str(name)}))


def _save(conn: sqlite3.Connection, s: StripeSettings) -> None:
    from .api.settings import put_group

    put_group(conn, "stripe", s)


class StripeError(Exception):
    pass


def _flat(params: dict[str, Any], prefix: str = "") -> dict[str, str]:
    """Stripe's forms: {"a": {"b": [1]}} → {"a[b][0]": "1"}."""
    out: dict[str, str] = {}
    for k, v in params.items():
        key = f"{prefix}[{k}]" if prefix else k
        if isinstance(v, dict):
            out |= _flat(v, key)
        elif isinstance(v, list):
            out |= _flat({str(i): x for i, x in enumerate(v)}, key)
        elif v is not None:
            out[key] = str(v).lower() if isinstance(v, bool) else str(v)
    return out


def call(
    s: StripeSettings, method: str, path: str, params: dict[str, Any] | None = None, once: str = ""
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {s.secret_key}", "Stripe-Version": VERSION}
    if s.connected_id:
        headers["Stripe-Account"] = s.connected_id
    if once:
        headers["Idempotency-Key"] = once
    data = _flat(params or {})
    try:
        with httpx.Client(transport=transport, timeout=20) as client:
            if method == "GET":
                r = client.get(f"{API}{path}", params=data, headers=headers)
            else:
                r = client.request(method, f"{API}{path}", data=data, headers=headers)
        body: dict[str, Any] = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise StripeError("Couldn't reach Stripe. Try again in a moment.") from exc
    if r.status_code >= 400:
        said = (body.get("error") or {}).get("message") or f"error {r.status_code}"
        raise StripeError(f"Stripe said: {said}")
    return body


# ---------------------------------------------------------------------------
# Buying


def price_row(conn: sqlite3.Connection, price_id: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT pr.*, p.name, p.slug, p.status, p.type FROM prices pr JOIN products p ON p.id = pr.product_id"
        " WHERE pr.id = ?",
        (price_id,),
    ).fetchone()
    return row


def checkout(
    conn: sqlite3.Connection, price: sqlite3.Row, url: str, account_id: str, member: sqlite3.Row | None, ref: str = ""
) -> str:
    """Start a Checkout. Returns where to send the buyer."""
    s = stripe_settings(conn)
    if not ready(conn):
        raise ProblemError(503, "no-stripe", "This can't be bought just yet", "Payments aren't set up.")
    meta = {"price": price["id"], "account": account_id, "ref": ref[:100]}
    item: dict[str, Any] = {
        "currency": price["currency"].lower(),
        "unit_amount": price["amount"],
        "product_data": {"name": price["name"]},
    }
    params: dict[str, Any] = {
        "success_url": f"{url}/thanks",
        "cancel_url": f"{url}/buy/{price['slug']}",
        "allow_promotion_codes": True,
        "metadata": meta,
        "line_items": [{"quantity": 1, "price_data": item}],
    }
    if member is not None:
        params["client_reference_id"] = member["id"]
        if member["stripe_customer"]:
            params["customer"] = member["stripe_customer"]
        else:
            params["customer_email"] = member["email"]
    if s.ask_terms:
        params["consent_collection"] = {"terms_of_service": "required"}
    if price["kind"] == "one_off":
        params["mode"] = "payment"
        params["payment_intent_data"] = {"metadata": meta}
        if "customer" not in params:
            params["customer_creation"] = "always"
    else:
        params["mode"] = "subscription"
        item["recurring"] = {"interval": price["interval"]}
        params["subscription_data"] = {"metadata": meta}
        if price["trial_days"] and not (
            member is not None and _subscribed_before(conn, member["id"], price["product_id"])
        ):
            params["subscription_data"]["trial_period_days"] = price["trial_days"]
    try:
        return str(call(s, "POST", "/checkout/sessions", params)["url"])
    except StripeError as exc:
        log.warning("Couldn't start a checkout: %s", exc)
        raise ProblemError(502, "stripe", "The payment page couldn't be opened", "Try again in a moment.") from exc


def _subscribed_before(conn: sqlite3.Connection, member_id: str, product_id: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM subscriptions WHERE member_id = ? AND product_id = ?", (member_id, product_id)
        ).fetchone()
    )


def current_subscription(conn: sqlite3.Connection, member_id: str, product_id: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM subscriptions WHERE member_id = ? AND product_id = ? AND status IN ('active', 'problem', 'ending')"
        " ORDER BY id DESC",
        (member_id, product_id),
    ).fetchone()
    return row


def portal_session(conn: sqlite3.Connection, member: sqlite3.Row, url: str) -> str:
    """Stripe's own page for changing a card or cancelling."""
    try:
        made = call(
            stripe_settings(conn), "POST", "/billing_portal/sessions",
            {"customer": member["stripe_customer"], "return_url": f"{url}/account"},
        )  # fmt: skip
    except StripeError as exc:
        log.warning("Couldn't open the billing portal: %s", exc)
        raise ProblemError(
            502, "stripe", "Your billing page couldn't be opened", "Get in touch and we'll help."
        ) from exc
    return str(made["url"])


def take_free(conn: sqlite3.Connection, price: sqlite3.Row, member_id: str) -> bool:
    """Call inside a transaction. A free price: once each. False if they've had it."""
    had = conn.execute(
        "SELECT 1 FROM grants WHERE member_id = ? AND product_id = ? AND source = 'free'",
        (member_id, price["product_id"]),
    ).fetchone()
    if had:
        return False
    ends = access.utc_in(days=price["access_days"]) if price["access_days"] else None
    grant_id = access.give(conn, member_id, price["product_id"], "free", ends)
    include(conn, member_id, price["product_id"], grant_id)
    return True


# ---------------------------------------------------------------------------
# Packs: buying one thing also gives another


def add_months(moment: datetime, months: int) -> datetime:
    n = moment.year * 12 + moment.month - 1 + months
    year, month = divmod(n, 12)
    for day in (moment.day, 30, 29, 28):
        try:
            return moment.replace(year=year, month=month + 1, day=day)
        except ValueError:
            continue
    raise AssertionError


def include(conn: sqlite3.Connection, member_id: str, product_id: str, grant_id: str | None) -> list[str]:
    """Call inside a transaction. Give what comes with a product. Returns their names."""
    today = clock.today(conn).isoformat()
    names = []
    for r in conn.execute(
        "SELECT i.*, p.name FROM includes i JOIN products p ON p.id = i.included_id WHERE i.product_id = ?",
        (product_id,),
    ).fetchall():
        if (r["from_date"] and today < r["from_date"]) or (r["to_date"] and today > r["to_date"]):
            continue
        held = conn.execute(
            "SELECT ends_at FROM grants WHERE member_id = ? AND product_id = ? AND removed_at IS NULL AND enabled = 1"
            " AND (ends_at IS NULL OR ends_at > ?)",
            (member_id, r["included_id"], now()),
        ).fetchall()
        if any(h["ends_at"] is None for h in held):
            continue  # theirs already, for good
        starts, ends = now(), None
        if r["days"] or r["months"]:
            if held:
                starts = max(h["ends_at"] for h in held)  # added to the end of what they have
            end = add_months(datetime.fromisoformat(starts), r["months"] or 0) + timedelta(days=r["days"] or 0)
            ends = access.iso(end)
        access.give(conn, member_id, r["included_id"], "included", ends, parent_id=grant_id, starts_at=starts)
        names.append(r["name"])
    return names


# ---------------------------------------------------------------------------
# What Stripe reports


@dataclass
class Place:
    """Where a report belongs: the business's database, name and member area."""

    conn: sqlite3.Connection
    business: str
    url: str
    app_url: str = ""


def check_signature(payload: bytes, header: str, secret: str, tolerance: int = 300) -> bool:
    parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
    stamp = next((v for k, v in parts if k.strip() == "t"), "")
    if not secret or not stamp.isdigit() or abs(time.time() - int(stamp)) > tolerance:
        return False
    want = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(want.encode(), v.encode()) for k, v in parts if k.strip() == "v1")


def hear(at: Place, event: dict[str, Any]) -> None:
    """Handle one report, once. Anything unexpected is raised, so Stripe tries again."""
    conn, kind, obj = at.conn, str(event["type"]), event["data"]["object"]
    with transaction(conn):
        fresh = conn.execute("INSERT OR IGNORE INTO stripe_events VALUES (?, ?)", (event["id"], now())).rowcount
        _save(conn, saved_settings(conn).model_copy(update={"heard_at": now()}))
        if not fresh:
            return
        conn.execute("DELETE FROM stripe_events WHERE at < ?", (access.utc_in(days=-90),))
        if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            _bought(at, obj)
        elif kind == "invoice.paid":
            _invoice_paid(at, obj)
        elif kind == "invoice.payment_failed":
            _mark(conn, _invoice_subscription(obj), "problem", only="active")
        elif kind == "customer.subscription.updated":
            _changed(conn, obj)
        elif kind == "customer.subscription.deleted":
            _stopped(conn, obj["id"])
        elif kind == "charge.refunded":
            _refunded(conn, obj)
        elif kind == "charge.dispute.created":
            _disputed(conn, obj)
        elif kind == "charge.dispute.closed" and obj.get("status") == "won":
            _dispute_won(conn, obj)


def _buyer(
    at: Place, reference: str | None, email: str, name: str, customer: str | None, source: str = "stripe"
) -> str:
    conn = at.conn
    row = conn.execute("SELECT id FROM members WHERE id = ?", (reference or "",)).fetchone()
    if row is None and customer:
        row = conn.execute("SELECT id FROM members WHERE stripe_customer = ?", (customer,)).fetchone()
    if row is not None:
        member_id = str(row["id"])
    else:
        member_id, _ = find_or_create(conn, email, name, source)
    if customer:
        conn.execute("UPDATE members SET stripe_customer = ? WHERE id = ?", (customer, member_id))
    return member_id


def _welcome(at: Place, member_id: str, product: str, extras: list[str], product_id: str = "") -> None:
    from . import courses

    member = at.conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    also = f" You also get {' and '.join(extras)}." if extras else ""
    portal.send_link(
        at.conn, member, at.business, at.url, f"Thank you. {product} is in your library.{also}", f"Your {product} is ready",
        after=courses.groups_words(at.conn, product_id) if product_id else "",
    )  # fmt: skip


def _order(
    conn: sqlite3.Connection, member_id: str, price: sqlite3.Row, ref: str, amount: int, currency: str,
    payment: str, subscription_id: str | None = None, provider: str = "stripe",
) -> str | None:  # fmt: skip
    """Note a payment. None if it's been noted before."""
    if conn.execute("SELECT 1 FROM orders WHERE stripe_ref = ?", (ref,)).fetchone():
        return None
    order_id = new_id("order")
    conn.execute(
        "INSERT INTO orders (id, member_id, product_id, price_id, subscription_id, amount, currency, stripe_ref,"
        " payment_intent, provider, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            order_id,
            member_id,
            price["product_id"],
            price["id"],
            subscription_id,
            amount,
            currency.upper(),
            ref,
            payment,
            provider,
            now(),
        ),
    )
    if amount:
        events.emit(conn, "sale.paid", sale(conn, order_id), f"/members/{member_id}")
    return order_id


def sale(conn: sqlite3.Connection, order_id: str) -> dict[str, Any]:
    o = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return {
        "person": events.person(conn, o["member_id"]),
        "product": events.product(conn, o["product_id"]),
        "order": {"id": o["id"], "amount": o["amount"] / 100, "currency": o["currency"], "refunded": o["refunded"] / 100,
                  "paid_at": o["created_at"], "paid_with": o["provider"], "payment": o["payment_intent"],
                  "stripe_payment": o["payment_intent"] if o["provider"] == "stripe" else "", "ref": o["ref"]},
    }  # fmt: skip


def _bought(at: Place, session: dict[str, Any]) -> None:
    conn = at.conn
    price = price_row(conn, str((session.get("metadata") or {}).get("price", "")))
    if price is None or session.get("payment_status") not in ("paid", "no_payment_required"):
        return  # something else in this Stripe account, or not paid yet
    who = session.get("customer_details") or {}
    member_id = _buyer(
        at, session.get("client_reference_id"), who.get("email") or "", who.get("name") or "", session.get("customer")
    )
    if session["mode"] == "subscription":
        _subscription(at, session["subscription"], price, member_id)
        return
    order_id = _order(
        conn, member_id, price, session["id"], session.get("amount_total") or 0, session.get("currency") or price["currency"],
        session.get("payment_intent") or "",
    )  # fmt: skip
    if order_id is None:
        return
    deliver(at, price, order_id, member_id, str((session.get("metadata") or {}).get("ref", "")))


def deliver(at: Place, price: sqlite3.Row, order_id: str, member_id: str, ref: str) -> None:
    """Call inside a transaction. Something's been paid for, once: here it is."""
    conn = at.conn
    conn.execute("UPDATE orders SET ref = ? WHERE id = ?", (ref, order_id))
    product = conn.execute("SELECT * FROM products WHERE id = ?", (price["product_id"],)).fetchone()
    if product["maker_url"]:
        _order_made(at, product, order_id, member_id, ref)
        return
    ends = access.utc_in(days=price["access_days"]) if price["access_days"] else None
    grant_id = access.give(conn, member_id, price["product_id"], "stripe", ends, order_id=order_id)
    _welcome(at, member_id, price["name"], include(conn, member_id, price["product_id"], grant_id), price["product_id"])


def _order_made(at: Place, product: sqlite3.Row, order_id: str, member_id: str, ref: str) -> None:
    """Something made to order: its maker is asked for it, and it's theirs when it's delivered."""
    from . import deliveries, mailout

    deliveries.ask_maker(at.conn, "report.ordered", product, order_id, member_id, ref, at.app_url)
    include(at.conn, member_id, product["id"], None)
    email = at.conn.execute("SELECT email FROM members WHERE id = ?", (member_id,)).fetchone()["email"]
    mailout.queue(
        at.conn, email, f"We're making your {product['name']}",
        f"Thank you. We're making your {product['name']} now, and we'll email you when it's ready.\n\n{at.business}\n",
    )  # fmt: skip


def _subscription(at: Place, stripe_id: str, price: sqlite3.Row, member_id: str) -> sqlite3.Row:
    """The subscription as Members keeps it, set up by whichever report arrives first."""
    conn = at.conn
    row: sqlite3.Row | None = conn.execute("SELECT * FROM subscriptions WHERE stripe_id = ?", (stripe_id,)).fetchone()
    if row is not None:
        return row
    s = stripe_settings(conn)
    # Until the invoice says exactly: a trial, or one month or year.
    moment = datetime.now(UTC)
    until = (
        moment + timedelta(days=price["trial_days"])
        if price["trial_days"]
        else add_months(moment, 12 if price["interval"] == "year" else 1)
    )
    grant_id = access.give(
        conn, member_id, price["product_id"], "stripe", access.iso(until + timedelta(days=s.grace_days))
    )  # fmt: skip
    sub_id = new_id("subscription")
    conn.execute(
        "INSERT INTO subscriptions (id, stripe_id, member_id, product_id, price_id, grant_id, paid_until, of_payments,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (sub_id, stripe_id, member_id, price["product_id"], price["id"], grant_id, access.iso(until),
         price["payments"] if price["kind"] == "plan" else None, now()),
    )  # fmt: skip
    _welcome(at, member_id, price["name"], include(conn, member_id, price["product_id"], grant_id), price["product_id"])
    made: sqlite3.Row = conn.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()
    return made


def _invoice_subscription(invoice: dict[str, Any]) -> str:
    parent = (invoice.get("parent") or {}).get("subscription_details") or {}
    return str(invoice.get("subscription") or parent.get("subscription") or "")


def _invoice_paid(at: Place, invoice: dict[str, Any]) -> None:
    conn = at.conn
    stripe_id = _invoice_subscription(invoice)
    if not stripe_id:
        return
    sub = conn.execute("SELECT * FROM subscriptions WHERE stripe_id = ?", (stripe_id,)).fetchone()
    if sub is None:
        details = invoice.get("subscription_details") or (invoice.get("parent") or {}).get("subscription_details") or {}
        price = price_row(conn, str((details.get("metadata") or {}).get("price", "")))
        if price is None:
            return
        member_id = _buyer(
            at, None, invoice.get("customer_email") or "", invoice.get("customer_name") or "", invoice.get("customer")
        )  # fmt: skip
        sub = _subscription(at, stripe_id, price, member_id)
    else:
        price = price_row(conn, sub["price_id"])
    assert price is not None
    payments, amount = sub["payments"], invoice.get("amount_paid") or 0
    if amount:
        order_id = _order(
            conn, sub["member_id"], price, invoice["id"], amount, invoice.get("currency") or price["currency"],
            invoice.get("payment_intent") or "", sub["id"],
        )  # fmt: skip
        if order_id is None:
            return
        payments += 1
    ends = [line["period"]["end"] for line in (invoice.get("lines") or {}).get("data", []) if line.get("period")]
    until = access.iso(datetime.fromtimestamp(max(ends), UTC)) if ends else sub["paid_until"]
    if payments > 1:
        until = max(until, sub["paid_until"])
    grant_id = sub["grant_id"]
    grant = conn.execute("SELECT * FROM grants WHERE id = ?", (grant_id,)).fetchone()
    if grant["removed_by"] in ("refund", "dispute"):  # refunded before, and now they've paid again
        grant_id = access.give(conn, sub["member_id"], sub["product_id"], "stripe", until)
    elif payments > 1 and amount and until > sub["paid_until"]:  # another paid period: its credits
        credits.for_period(conn, grant_id, sub["paid_until"], until)
    done = sub["of_payments"] is not None and payments >= sub["of_payments"]
    status = "completed" if done else ("ending" if sub["status"] == "ending" else "active")
    conn.execute(
        "UPDATE subscriptions SET payments = ?, paid_until = ?, status = ?, grant_id = ?, must_cancel = ? WHERE id = ?",
        (payments, until, status, grant_id, int(done or sub["must_cancel"]), sub["id"]),
    )
    _move_end(conn, sub["id"])
    if done:
        access.note_event(conn, sub["member_id"], sub["product_id"], "paid in full", "for good", grant_id=grant_id)


def _move_end(conn: sqlite3.Connection, sub_id: str) -> None:
    """A subscription's grant ends when what's been paid runs out (with a few days' grace while
    it's renewing). Staff making it permanent is left alone."""
    sub = conn.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()
    if sub["status"] == "completed":
        ends = None
    else:
        grace = stripe_settings(conn).grace_days if sub["status"] in ("active", "problem") else 0
        ends = access.iso(datetime.fromisoformat(sub["paid_until"]) + timedelta(days=grace))
        grant = conn.execute("SELECT ends_at FROM grants WHERE id = ?", (sub["grant_id"],)).fetchone()
        if grant is None or grant["ends_at"] is None:
            return
    conn.execute("UPDATE grants SET ends_at = ?, end_noted = 0 WHERE id = ?", (ends, sub["grant_id"]))


def _mark(conn: sqlite3.Connection, stripe_id: str, status: str, only: str = "") -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM subscriptions WHERE stripe_id = ? AND status NOT IN ('completed', 'cancelled')", (stripe_id,)
    ).fetchone()
    if row is not None and (not only or row["status"] == only):
        conn.execute("UPDATE subscriptions SET status = ? WHERE id = ?", (status, row["id"]))
    return row


def _changed(conn: sqlite3.Connection, obj: dict[str, Any]) -> None:
    plan = conn.execute("SELECT of_payments FROM subscriptions WHERE stripe_id = ?", (obj["id"],)).fetchone()
    capped = plan is not None and plan["of_payments"] is not None  # its cancel_at is ours (cap_plans)
    if obj.get("cancel_at_period_end") or (obj.get("cancel_at") and not capped):
        status = "ending"
    elif obj.get("status") in ("past_due", "unpaid"):
        status = "problem"
    elif obj.get("status") in ("active", "trialing"):
        status = "active"
    else:
        return
    row = _mark(conn, obj["id"], status)
    if row is not None:
        _move_end(conn, row["id"])


def _stopped(conn: sqlite3.Connection, stripe_id: str) -> None:
    row = _mark(conn, stripe_id, "cancelled")
    if row is None:
        conn.execute("UPDATE subscriptions SET must_cancel = 0 WHERE stripe_id = ?", (stripe_id,))
        return
    conn.execute("UPDATE subscriptions SET must_cancel = 0 WHERE id = ?", (row["id"],))
    if row["status"] != "problem":  # after a failed payment they keep the few days' grace
        _move_end(conn, row["id"])
    access.note_event(
        conn, row["member_id"], row["product_id"], "cancelled", f"paid to {row['paid_until'][:10]}", by="Stripe"
    )


# ---------------------------------------------------------------------------
# Money going back


def _order_for(conn: sqlite3.Connection, obj: dict[str, Any]) -> sqlite3.Row | None:
    refs = [x for x in (obj.get("payment_intent"), obj.get("invoice")) if x]
    for ref in refs:
        row: sqlite3.Row | None = conn.execute(
            "SELECT * FROM orders WHERE payment_intent = ? OR stripe_ref = ?", (ref, ref)
        ).fetchone()
        if row is not None:
            return row
    return None


def _order_grants(conn: sqlite3.Connection, order: sqlite3.Row) -> list[str]:
    """The grants a payment is behind: for a subscription, only if it's the newest payment."""
    if order["subscription_id"] is None:
        return [r["id"] for r in conn.execute("SELECT id FROM grants WHERE order_id = ?", (order["id"],))]
    newest = conn.execute(
        "SELECT id FROM orders WHERE subscription_id = ? ORDER BY id DESC LIMIT 1", (order["subscription_id"],)
    ).fetchone()
    if newest["id"] != order["id"]:
        return []
    sub = conn.execute("SELECT grant_id FROM subscriptions WHERE id = ?", (order["subscription_id"],)).fetchone()
    return [sub["grant_id"]]


def take_back(conn: sqlite3.Connection, order: sqlite3.Row, why: str) -> None:
    """Call inside a transaction. Remove what a payment gave, and (unless it's to be kept) the bonus."""
    for grant_id in _order_grants(conn, order):
        ids = [grant_id]
        if not order["keep_included"]:
            ids += [r["id"] for r in conn.execute("SELECT id FROM grants WHERE parent_id = ?", (grant_id,))]
        for g in ids:
            access.remove(conn, g, why)
            conn.execute("UPDATE grants SET removed_by = ? WHERE id = ? AND removed_by = ''", (why, g))


def _refunded(conn: sqlite3.Connection, charge: dict[str, Any]) -> None:
    order = _order_for(conn, charge)
    if order is not None:
        note_refund(conn, order, int(charge.get("amount_refunded") or 0), bool(charge.get("refunded")))


def note_refund(conn: sqlite3.Connection, order: sqlite3.Row, amount: int, whole: bool) -> None:
    if order["status"] == "refunded" or amount <= order["refunded"]:
        return
    conn.execute(
        "UPDATE orders SET status = ?, refunded = ? WHERE id = ?",
        ("refunded" if whole else "part_refunded", amount, order["id"]),
    )
    if whole:
        take_back(conn, order, "refund")
    events.emit(conn, "sale.refunded", sale(conn, order["id"]), f"/members/{order['member_id']}")


def _disputed(conn: sqlite3.Connection, dispute: dict[str, Any]) -> None:
    order = _order_for(conn, dispute)
    if order is not None:
        open_dispute(conn, order)


def open_dispute(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    if order["status"] in ("paid", "part_refunded"):
        conn.execute("UPDATE orders SET status = 'disputed' WHERE id = ?", (order["id"],))
        take_back(conn, order, "dispute")


def _dispute_won(conn: sqlite3.Connection, dispute: dict[str, Any]) -> None:
    order = _order_for(conn, dispute)
    if order is not None:
        win_dispute(conn, order)


def win_dispute(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    if order["status"] != "disputed":
        return
    conn.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order["id"],))
    for grant_id in _order_grants(conn, order):
        for r in conn.execute(
            "SELECT * FROM grants WHERE (id = ? OR parent_id = ?) AND removed_by = 'dispute'", (grant_id, grant_id)
        ).fetchall():
            conn.execute("UPDATE grants SET removed_at = NULL, removed_by = '' WHERE id = ?", (r["id"],))
            access.note_event(
                conn, r["member_id"], r["product_id"], "given back", "the dispute was won", grant_id=r["id"]
            )


def refund(conn: sqlite3.Connection, order: sqlite3.Row, keep_included: bool) -> None:
    """Staff giving all of a payment back."""
    if order["status"] not in ("paid", "part_refunded") or not order["payment_intent"]:
        raise ProblemError(409, "no-refund", "That can't be refunded here", "Refund it in Stripe or PayPal instead.")
    with transaction(conn):
        conn.execute("UPDATE orders SET keep_included = ? WHERE id = ?", (int(keep_included), order["id"]))
    if order["provider"] == "paypal":
        from . import paypal

        paypal.refund(conn, order)
    else:
        try:
            call(
                stripe_settings(conn),
                "POST",
                "/refunds",
                {"payment_intent": order["payment_intent"]},
                f"refund-{order['id']}",
            )
        except StripeError as exc:
            raise ProblemError(502, "stripe", "The refund didn't go through", str(exc)) from exc
    with transaction(conn):
        fresh = conn.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()
        note_refund(conn, fresh, fresh["amount"], True)


# ---------------------------------------------------------------------------
# Telling Stripe to stop charging


def stop_charging(conn: sqlite3.Connection, member_id: str, product_id: str) -> None:
    """Call inside a transaction; `cancel_due` then tells Stripe."""
    conn.execute(
        "UPDATE subscriptions SET must_cancel = 1 WHERE member_id = ? AND product_id = ?"
        " AND status IN ('active', 'problem', 'ending')",
        (member_id, product_id),
    )


def cancel_due(conn: sqlite3.Connection) -> int:
    done = 0
    for sub in conn.execute("SELECT * FROM subscriptions WHERE must_cancel = 1").fetchall():
        try:
            call(stripe_settings(conn), "DELETE", f"/subscriptions/{sub['stripe_id']}")
        except StripeError as exc:
            if "No such subscription" not in str(exc):  # it's already stopped
                log.warning("Couldn't stop subscription %s (will try again): %s", sub["stripe_id"], exc)
                continue
        with transaction(conn):
            _stopped(conn, sub["stripe_id"])
        done += 1
    return done


def cap_plans(conn: sqlite3.Connection) -> int:
    """Members stops a payment plan at its last payment. In case it never hears of that payment,
    Stripe is also told, up front, when to stop: just before one more would be due."""
    done = 0
    for sub in conn.execute(
        "SELECT s.*, p.interval FROM subscriptions s JOIN prices p ON p.id = s.price_id"
        " WHERE s.of_payments IS NOT NULL AND s.capped = 0 AND s.status IN ('active', 'problem')"
    ).fetchall():
        months = sub["of_payments"] * (12 if sub["interval"] == "year" else 1)
        stop = add_months(datetime.fromisoformat(sub["created_at"]), months) - timedelta(days=1)
        try:
            call(stripe_settings(conn), "POST", f"/subscriptions/{sub['stripe_id']}",
                 {"cancel_at": int(stop.timestamp()), "proration_behavior": "none"})  # fmt: skip
        except StripeError as exc:
            log.warning("Couldn't set when plan %s stops (will try again): %s", sub["stripe_id"], exc)
            continue
        with transaction(conn):
            conn.execute("UPDATE subscriptions SET capped = 1 WHERE id = ?", (sub["id"],))
        done += 1
    return done


def run(settings: Settings) -> None:
    for where, _ in access.each_account(settings):
        conn = connect(where.database_path)
        try:
            cancel_due(conn)
            cap_plans(conn)
        finally:
            conn.close()


JOBS.append(Job("billing", 60, run))


# ---------------------------------------------------------------------------
# Connecting


def connect_key(conn: sqlite3.Connection, secret_key: str, hook_url: str) -> StripeSettings:
    """Check a secret key and have Stripe report to this address. The settings to save."""
    s = StripeSettings(**{**saved_settings(conn).model_dump(), "secret_key": secret_key, "connected_id": ""})
    try:
        who = call(s, "GET", "/account")
    except StripeError as exc:
        raise ProblemError(422, "stripe", "That key doesn't work", str(exc)) from exc
    name = ((who.get("business_profile") or {}).get("name") or (who.get("settings") or {}).get("dashboard", {}).get("display_name")
            or who.get("id") or "")  # fmt: skip
    secret = ""
    if hook_url.startswith("https://"):
        try:
            for old in call(s, "GET", "/webhook_endpoints", {"limit": 100}).get("data", []):
                if old.get("url") == hook_url:
                    call(s, "DELETE", f"/webhook_endpoints/{old['id']}")
            made = call(
                s, "POST", "/webhook_endpoints", {"url": hook_url, "enabled_events": HEARS, "api_version": VERSION}
            )  # fmt: skip
            secret = made["secret"]
        except StripeError as exc:
            log.warning("Couldn't set up Stripe's reports: %s", exc)  # the owner can do it by hand
    return s.model_copy(update={"webhook_secret": secret, "business": str(name), "heard_at": ""})


def parse(payload: bytes) -> dict[str, Any]:
    event: dict[str, Any] = json.loads(payload)
    return event
