"""Paying once, through PayPal. (Subscriptions and payment plans are Stripe's; see billing.py.)

Someone buying is sent to PayPal, agrees to pay, and comes back; Members then takes the payment
("captures" it) and gives them what they bought. If they never come back, PayPal's report that they
agreed, or a check every few minutes, does the same. Whichever is first: each sale is settled once.

What was agreed (the price, the amount, who) is kept here when they set out, in `paypal_sales`. Nothing
in the address they come back to, or in a report, is believed: PayPal is always asked.
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import threading
import time
from decimal import Decimal
from typing import Annotated, Any
from urllib.parse import quote

import httpx
from pydantic import Field

from . import access, billing, tenancy
from .api.settings import get_group, put_group
from .billing import Place
from .config import Settings
from .db import connect, now, transaction
from .errors import ProblemError
from .schemas import Strict
from .worker import JOBS, Job

log = logging.getLogger("members.paypal")

LIVE, TEST = "https://api-m.paypal.com", "https://api-m.sandbox.paypal.com"
HEARS = [
    "CHECKOUT.ORDER.APPROVED", "PAYMENT.CAPTURE.COMPLETED", "PAYMENT.CAPTURE.DENIED", "PAYMENT.CAPTURE.DECLINED",
    "PAYMENT.CAPTURE.REFUNDED", "PAYMENT.CAPTURE.REVERSED", "CUSTOMER.DISPUTE.CREATED", "CUSTOMER.DISPUTE.RESOLVED",
]  # fmt: skip

CURRENCIES = frozenset(
    [
        "AUD",
        "CAD",
        "CHF",
        "CZK",
        "DKK",
        "EUR",
        "GBP",
        "HKD",
        "HUF",
        "ILS",
        "JPY",
        "MXN",
        "NOK",
        "NZD",
        "PHP",
        "PLN",
        "SEK",
        "SGD",
        "THB",
        "TWD",
        "USD",
    ]
)
WHOLE = frozenset({"HUF", "JPY", "TWD"})
"""PayPal takes these in whole units only."""

# Tests replace this with a pretend PayPal.
transport: httpx.BaseTransport | None = None


class PayPalSettings(Strict):
    client_id: Annotated[str, Field(max_length=200)] = ""
    secret: Annotated[str, Field(max_length=200)] = ""
    live: bool = False
    webhook_id: str = ""
    heard_at: str = ""
    """When PayPal last reported something."""

    @property
    def base(self) -> str:
        return LIVE if self.live else TEST


class PayPalError(Exception):
    def __init__(self, words: str, status: int = 0, issue: str = "") -> None:
        super().__init__(words)
        self.status = status
        self.issue = issue


def paypal_settings(conn: sqlite3.Connection) -> PayPalSettings:
    result: PayPalSettings = get_group(conn, "paypal", PayPalSettings)
    return result


def ready(conn: sqlite3.Connection) -> bool:
    s = paypal_settings(conn)
    return bool(s.client_id and s.secret)


def sells(conn: sqlite3.Connection, price: sqlite3.Row) -> bool:
    """Can this price be paid with PayPal?"""
    if price["kind"] != "one_off" or price["currency"].upper() not in CURRENCIES or not ready(conn):
        return False
    currency = price["currency"].upper()
    return currency not in WHOLE or currency == "JPY" or price["amount"] % 100 == 0


# ---------------------------------------------------------------------------
# Money: here it's whole cents (whole yen), there it's "49.00"


def figure(amount: int, currency: str) -> str:
    if currency == "JPY":
        return str(amount)
    return str(amount // 100) if currency in WHOLE else f"{amount // 100}.{amount % 100:02d}"


def cents(money: dict[str, Any]) -> tuple[int, str]:
    currency = str(money["currency_code"]).upper()
    value = Decimal(str(money["value"]))
    return int(value if currency == "JPY" else value * 100), currency


# ---------------------------------------------------------------------------
# Calling PayPal

_tokens: dict[tuple[str, str, str], tuple[str, float]] = {}
_lock = threading.Lock()


def _token(client: httpx.Client, s: PayPalSettings) -> str:
    key = (s.base, s.client_id, s.secret)
    with _lock:
        known = _tokens.get(key)
    if known and known[1] > time.monotonic():
        return known[0]
    r = client.post(
        f"{s.base}/v1/oauth2/token", data={"grant_type": "client_credentials"}, auth=(s.client_id, s.secret)
    )
    if r.status_code in (400, 401):
        raise PayPalError("PayPal didn't accept the Client ID and Secret.", 401)
    if r.status_code >= 400:
        raise PayPalError("Couldn't reach PayPal. Try again in a moment.", r.status_code)
    body = r.json()
    token = str(body["access_token"])
    with _lock:
        _tokens[key] = (token, time.monotonic() + max(0, int(body.get("expires_in", 0)) - 60))
    return token


def call(s: PayPalSettings, method: str, path: str, body: Any = None, once: str = "") -> dict[str, Any]:
    """`body` is JSON, or text that already is. `once`: PayPal does this only once, however often it's asked."""
    headers = {"Content-Type": "application/json", "Prefer": "return=representation"}
    if once:
        headers["PayPal-Request-Id"] = once
    content = body if isinstance(body, str) else json.dumps(body) if body is not None else None
    try:
        with httpx.Client(transport=transport, timeout=30) as client:
            for attempt in (1, 2):
                headers["Authorization"] = f"Bearer {_token(client, s)}"
                r = client.request(method, f"{s.base}{path}", content=content, headers=headers)
                if r.status_code != 401 or attempt == 2:
                    break
                with _lock:  # it's run out early
                    _tokens.pop((s.base, s.client_id, s.secret), None)
        said: dict[str, Any] = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise PayPalError("Couldn't reach PayPal. Try again in a moment.") from exc
    if r.status_code >= 400:
        details = said.get("details") or [{}]
        issue = str(details[0].get("issue") or said.get("name") or "")
        words = details[0].get("description") or said.get("message") or f"error {r.status_code}"
        raise PayPalError(f"PayPal said: {words}", r.status_code, issue)
    return said


# ---------------------------------------------------------------------------
# Connecting


def connect_account(client_id: str, secret: str, hook_url: str) -> PayPalSettings:
    """Check the Client ID and Secret, and have PayPal report to this address. The settings to save."""
    for live in (True, False):
        s = PayPalSettings(client_id=client_id, secret=secret, live=live)
        try:
            with httpx.Client(transport=transport, timeout=30) as client:
                _token(client, s)
            break
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise ProblemError(502, "paypal", "Couldn't reach PayPal", "Try again in a moment.") from exc
        except PayPalError as exc:
            if exc.status != 401:
                raise ProblemError(502, "paypal", "Couldn't reach PayPal", "Try again in a moment.") from exc
    else:
        raise ProblemError(
            422, "paypal", "Those don't work", "Check that you copied all of the Client ID and all of the Secret."
        )
    if not hook_url.startswith("https://"):
        return s  # PayPal only reports to a secure address
    try:
        _forget_hook(s, hook_url)
        wanted = {"url": hook_url, "event_types": [{"name": name} for name in HEARS]}
        s = s.model_copy(update={"webhook_id": str(call(s, "POST", "/v1/notifications/webhooks", wanted)["id"])})
    except (PayPalError, KeyError) as exc:
        log.warning("Couldn't set up PayPal's reports: %s", exc)
    return s


def _forget_hook(s: PayPalSettings, hook_url: str) -> None:
    for old in call(s, "GET", "/v1/notifications/webhooks").get("webhooks", []):
        if old.get("url") == hook_url:
            call(s, "DELETE", f"/v1/notifications/webhooks/{quote(str(old['id']), safe='')}")


# ---------------------------------------------------------------------------
# Buying


def start(conn: sqlite3.Connection, price: sqlite3.Row, url: str, member: sqlite3.Row | None, ref: str = "") -> str:
    """Set out to PayPal. Returns where to send the buyer."""
    if not sells(conn, price):
        raise ProblemError(503, "no-paypal", "This can't be bought with PayPal")
    s = paypal_settings(conn)
    sale_id, currency = secrets.token_urlsafe(24), price["currency"].upper()
    with transaction(conn):
        conn.execute(
            "INSERT INTO paypal_sales (id, price_id, member_id, ref, amount, currency, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sale_id, price["id"], member["id"] if member is not None else None, ref[:100], price["amount"], currency, now()),
        )  # fmt: skip
    unit = {
        "custom_id": sale_id,
        "description": price["name"][:127],
        "amount": {"currency_code": currency, "value": figure(price["amount"], currency)},
    }
    back = {
        "return_url": f"{url}/paypal/return?sale={sale_id}",
        "cancel_url": f"{url}/buy/{price['slug']}",
        "user_action": "PAY_NOW",
        "shipping_preference": "NO_SHIPPING",
    }
    try:
        made = call(
            s, "POST", "/v2/checkout/orders",
            {"intent": "CAPTURE", "purchase_units": [unit], "payment_source": {"paypal": {"experience_context": back}}},
            f"start-{sale_id}",
        )  # fmt: skip
        go = next(x["href"] for x in made["links"] if x["rel"] in ("payer-action", "approve"))
    except (PayPalError, KeyError, StopIteration) as exc:
        log.warning("Couldn't start a PayPal payment: %s", exc)
        raise ProblemError(502, "paypal", "PayPal couldn't be opened", "Try again in a moment.") from exc
    with transaction(conn):
        conn.execute("UPDATE paypal_sales SET paypal_id = ? WHERE id = ?", (str(made["id"]), sale_id))
    return str(go)


def _sale(conn: sqlite3.Connection, sale_id: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM paypal_sales WHERE id = ?", (sale_id,)).fetchone()
    return row


def finish(at: Place, sale_id: str) -> sqlite3.Row:
    """They've been to PayPal: take the payment, if they agreed to it. The sale as it is now: paid,
    pending (PayPal's checking it), failed, or still only started. Asking again does no harm."""
    sale = _sale(at.conn, sale_id)
    if sale is None or not sale["paypal_id"]:
        raise ProblemError(404, "not-found", "Page not found")
    if sale["status"] in ("paid", "failed"):
        return sale
    s = paypal_settings(at.conn)
    path = f"/v2/checkout/orders/{quote(sale['paypal_id'], safe='')}"
    order = call(s, "GET", path)
    if order.get("status") == "APPROVED":
        try:
            order = call(s, "POST", f"{path}/capture", {}, f"capture-{sale_id}")
        except PayPalError as exc:
            if exc.issue == "ORDER_ALREADY_CAPTURED":
                order = call(s, "GET", path)
            elif exc.status == 422:  # their card was refused, say: they can go back and choose another
                log.info("PayPal wouldn't take sale %s: %s", sale["paypal_id"], exc)
                return sale
            else:
                raise
    with transaction(at.conn):
        _settle(at, sale_id, order)
    done = _sale(at.conn, sale_id)
    assert done is not None
    return done


def _settle(at: Place, sale_id: str, order: dict[str, Any]) -> None:
    """Call inside a transaction, with PayPal's own answer about the order."""
    conn = at.conn
    sale = _sale(conn, sale_id)
    if sale is None or sale["status"] in ("paid", "failed"):
        return
    unit = (order.get("purchase_units") or [{}])[0]
    captures = (unit.get("payments") or {}).get("captures") or []
    if order.get("id") != sale["paypal_id"] or not captures:
        return
    capture = captures[-1]
    state = capture.get("status")
    if state == "PENDING":
        conn.execute("UPDATE paypal_sales SET status = 'pending' WHERE id = ?", (sale_id,))
        return
    if state in ("DECLINED", "FAILED"):
        conn.execute("UPDATE paypal_sales SET status = 'failed' WHERE id = ?", (sale_id,))
        return
    if state != "COMPLETED":  # refunded before it was ever noted, say
        log.warning("PayPal sale %s is %s; left alone", sale["paypal_id"], state)
        return
    if cents(capture["amount"]) != (sale["amount"], sale["currency"]):
        log.error("PayPal sale %s was for a different amount: %s", sale["paypal_id"], capture["amount"])
        return
    price = billing.price_row(conn, sale["price_id"])
    if price is None:
        log.error("PayPal sale %s is for a price that's gone", sale["paypal_id"])
        return
    payer = order.get("payer") or (order.get("payment_source") or {}).get("paypal") or {}
    name = payer.get("name") or {}
    full = " ".join(x for x in (name.get("given_name"), name.get("surname")) if x)
    email = str(payer.get("email_address") or "")
    if not email and not sale["member_id"]:
        log.error("PayPal didn't say who paid for sale %s", sale["paypal_id"])
        return
    member_id = billing._buyer(at, sale["member_id"], email, full, None, "paypal")
    order_id = billing._order(
        conn, member_id, price, f"paypal:{sale['paypal_id']}", sale["amount"], sale["currency"], str(capture["id"]),
        provider="paypal",
    )  # fmt: skip
    conn.execute(
        "UPDATE paypal_sales SET status = 'paid', order_id = ?, member_id = ? WHERE id = ?",
        (order_id, member_id, sale_id),
    )
    if order_id is not None:
        billing.deliver(at, price, order_id, member_id, sale["ref"])


# ---------------------------------------------------------------------------
# Refunds


def refund(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    """Give all that's left of a payment back."""
    path = f"/v2/payments/captures/{quote(order['payment_intent'], safe='')}/refund"
    try:
        call(paypal_settings(conn), "POST", path, {}, f"refund-{order['id']}")
    except PayPalError as exc:
        if exc.issue != "CAPTURE_FULLY_REFUNDED":  # it's been done in PayPal already
            raise ProblemError(502, "paypal", "The refund didn't go through", str(exc)) from exc


# ---------------------------------------------------------------------------
# What PayPal reports

_HEADERS = {
    "auth_algo": "paypal-auth-algo",
    "cert_url": "paypal-cert-url",
    "transmission_id": "paypal-transmission-id",
    "transmission_sig": "paypal-transmission-sig",
    "transmission_time": "paypal-transmission-time",
}


def genuine(s: PayPalSettings, headers: Any, payload: bytes) -> dict[str, Any] | None:
    """The report, if PayPal says it's really from PayPal, and for us."""
    proof = {k: headers.get(h, "") for k, h in _HEADERS.items()}
    if not s.webhook_id or not all(proof.values()):
        return None
    try:
        text = payload.decode()
        event = json.loads(text)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    # The report goes back exactly as it came, or its signature wouldn't match.
    asked = json.dumps({**proof, "webhook_id": s.webhook_id})[:-1] + f', "webhook_event": {text}}}'
    said = call(s, "POST", "/v1/notifications/verify-webhook-signature", asked)
    return event if said.get("verification_status") == "SUCCESS" else None


def hear(at: Place, event: dict[str, Any]) -> None:
    """Handle one report, once. Anything unexpected is raised, so PayPal tries again."""
    conn, kind, thing = at.conn, str(event.get("event_type")), event.get("resource") or {}
    seen = f"paypal:{event.get('id')}"
    with transaction(conn):
        put_group(conn, "paypal", paypal_settings(conn).model_copy(update={"heard_at": now()}))
        if conn.execute("SELECT 1 FROM stripe_events WHERE id = ?", (seen,)).fetchone():
            return
    if kind in (
        "CHECKOUT.ORDER.APPROVED",
        "PAYMENT.CAPTURE.COMPLETED",
        "PAYMENT.CAPTURE.DENIED",
        "PAYMENT.CAPTURE.DECLINED",
    ):
        related = (thing.get("supplementary_data") or {}).get("related_ids") or {}
        paypal_id = thing.get("id") if kind.startswith("CHECKOUT") else related.get("order_id")
        sale = conn.execute(
            "SELECT id FROM paypal_sales WHERE (paypal_id = ? OR id = ?) AND paypal_id != ''",
            (paypal_id or "", thing.get("custom_id") or ""),
        ).fetchone()
        if sale is not None:
            finish(at, sale["id"])
    with transaction(conn):
        if not conn.execute("INSERT OR IGNORE INTO stripe_events VALUES (?, ?)", (seen, now())).rowcount:
            return
        if kind == "PAYMENT.CAPTURE.REFUNDED":
            _refunded(conn, thing)
        elif kind == "PAYMENT.CAPTURE.REVERSED":
            _disputed(conn, [_capture_of(thing)])
        elif kind == "CUSTOMER.DISPUTE.CREATED":
            _disputed(conn, _captures_in(thing))
        elif kind == "CUSTOMER.DISPUTE.RESOLVED":
            outcome = (thing.get("dispute_outcome") or {}).get("outcome_code")
            if outcome in ("RESOLVED_SELLER_FAVOUR", "CANCELED_BY_BUYER"):
                for order in _orders(conn, _captures_in(thing)):
                    billing.win_dispute(conn, order)


def _capture_of(thing: dict[str, Any]) -> str:
    """Which payment a refund is of: PayPal links "up" to it."""
    up = next((str(x.get("href", "")) for x in thing.get("links") or [] if x.get("rel") == "up"), "")
    return up.rpartition("/captures/")[2] if "/captures/" in up else str(thing.get("id") or "")


def _captures_in(dispute: dict[str, Any]) -> list[str]:
    return [str(t.get("seller_transaction_id") or "") for t in dispute.get("disputed_transactions") or []]


def _orders(conn: sqlite3.Connection, captures: list[str]) -> list[sqlite3.Row]:
    found = []
    for capture in captures:
        found += conn.execute(
            "SELECT * FROM orders WHERE provider = 'paypal' AND payment_intent = ? AND payment_intent != ''", (capture,)
        ).fetchall()
    return found


def _refunded(conn: sqlite3.Connection, thing: dict[str, Any]) -> None:
    for order in _orders(conn, [_capture_of(thing)]):
        total = (thing.get("seller_payable_breakdown") or {}).get("total_refunded_amount") or thing.get("amount")
        if total:
            amount, _ = cents(total)
            billing.note_refund(conn, order, amount, amount >= order["amount"])


def _disputed(conn: sqlite3.Connection, captures: list[str]) -> None:
    for order in _orders(conn, captures):
        billing.open_dispute(conn, order)


# ---------------------------------------------------------------------------
# In case they never came back, and PayPal's report never arrived


def check(at: Place) -> int:
    """Ask PayPal about sales nobody's finished. How many are now paid."""
    conn, paid = at.conn, 0
    if not ready(conn):
        return 0
    for sale in conn.execute(
        "SELECT id FROM paypal_sales WHERE paypal_id != '' AND ((status = 'started' AND created_at BETWEEN ? AND ?)"
        " OR (status = 'pending' AND created_at > ?)) ORDER BY created_at LIMIT 100",
        (access.utc_in(hours=-6), access.utc_in(minutes=-3), access.utc_in(days=-30)),
    ).fetchall():
        try:
            paid += finish(at, sale["id"])["status"] == "paid"
        except PayPalError as exc:
            if exc.status != 404:  # never agreed to, and PayPal's forgotten it
                log.warning("Couldn't check a PayPal sale (will try again): %s", exc)
    with transaction(conn):
        conn.execute(
            "DELETE FROM paypal_sales WHERE status IN ('started', 'failed') AND created_at < ?",
            (access.utc_in(days=-7),),
        )
    return paid


def run(settings: Settings) -> None:
    from .portal import home_url

    main = connect(settings.database_path)
    try:
        for where, _ in access.each_account(settings):
            conn = connect(where.database_path)
            try:
                business = tenancy.get(main, where.account_id)["name"] or "Members"
                check(Place(conn, business, home_url(settings, where), where.app_url))
            except Exception:
                log.exception("Couldn't check PayPal for %s", where.account_id)
            finally:
                conn.close()
    finally:
        main.close()


JOBS.append(Job("paypal", 300, run))
