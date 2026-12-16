"""Buying: a product's prices, Stripe's Checkout and billing page, PayPal, and what both report."""

from __future__ import annotations

import os
import sqlite3
from typing import Annotated, Any

from fastapi import Form, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from .. import access, billing, courses, paypal, tenancy
from ..api.members import find_or_create
from ..db import connect, transaction
from ..errors import ProblemError
from . import C, Csrf, home_url, money, routes, send_link, throttled, visitor_ip


def price_words(p: sqlite3.Row) -> str:
    amount = money(p["amount"], p["currency"])
    if p["kind"] == "free":
        return f"Free for {p['access_days']} days" if p["access_days"] else "Free"
    if p["kind"] == "one_off":
        return f"{amount} for {p['access_days']} days" if p["access_days"] else amount
    if p["kind"] == "plan":
        return f"{p['payments']} payments of {amount}, one a {p['interval']}"
    return f"{amount} a {p['interval']}" + (f", after {p['trial_days']} days free" if p["trial_days"] else "")


@routes.get("/buy/{slug}")
def offer(ctx: C, slug: str, price: str = "", ref: str = "", said: str = "") -> Response:
    row = ctx.conn.execute("SELECT * FROM products WHERE slug = ? AND status = 'live'", (slug,)).fetchone()
    if row is None:
        raise ProblemError(404, "not-found", "That isn't for sale")
    prices = [
        p
        for p in ctx.conn.execute(
            "SELECT * FROM prices WHERE product_id = ? AND active = 1 ORDER BY position, id", (row["id"],)
        )
        if not price or p["id"] == price
    ]
    card = billing.ready(ctx.conn)
    offers = [(p, price_words(p), card and p["kind"] != "free", paypal.sells(ctx.conn, p)) for p in prices]
    offers = [o for o in offers if o[0]["kind"] == "free" or o[2] or o[3]]
    held = None
    if ctx.member is not None:
        held = next((h for h in access.holdings(ctx.conn, ctx.member["id"]) if h["product_id"] == row["id"]), None)
    owned = held is not None and held["state"] == "active" and (held["permanent"] or held.get("billing") == "charging")
    return ctx.page(
        "buy.html", product=row, offers=offers, owned=owned, ref=ref[:100], refused=said == "refused",
        groups=courses.groups_of_product(ctx.conn, row["id"]),
        terms=billing.saved_settings(ctx.conn).ask_terms,
    )  # fmt: skip


@routes.post("/buy/{slug}")
def buy(
    ctx: C,
    slug: str,
    price: Annotated[str, Form()] = "",
    ref: Annotated[str, Form(max_length=100)] = "",
    email: Annotated[str, Form(max_length=254)] = "",
    pay: Annotated[str, Form(max_length=20)] = "",
    agree: Annotated[str, Form(max_length=5)] = "",
) -> Response:
    row = billing.price_row(ctx.conn, price)
    if row is None or not row["active"] or row["status"] != "live" or row["slug"] != slug:
        raise ProblemError(404, "not-found", "That isn't for sale")
    if ctx.viewer:
        raise ProblemError(403, "view-only", "You're looking as this member", "Nothing can be bought here.")
    if throttled(ctx.conn, f"buy:{visitor_ip(ctx.request)}", 30, 60):
        raise ProblemError(429, "slow-down", "Too many tries", "Wait a while, then try again.")
    if row["kind"] != "free":
        if ctx.member is not None and billing.current_subscription(ctx.conn, ctx.member["id"], row["product_id"]):
            raise ProblemError(409, "have-it", "You already have this", "Change how you pay from your account page.")
        if pay == "paypal":
            if billing.saved_settings(ctx.conn).ask_terms and not agree:
                raise ProblemError(422, "terms", "Agree to the terms first", "Go back and tick the box.")
            return RedirectResponse(paypal.start(ctx.conn, row, ctx.url, ctx.member, ref), 303)
        return RedirectResponse(billing.checkout(ctx.conn, row, ctx.url, ctx.where.account_id, ctx.member, ref), 303)
    return _free(ctx, row, email)


def _free(ctx: C, price: sqlite3.Row, email: str) -> Response:
    if ctx.member is not None:
        with transaction(ctx.conn):
            billing.take_free(ctx.conn, price, ctx.member["id"])
        return ctx.go("/")
    email = email.strip().lower()
    local, _, host = email.partition("@")
    if not local or "." not in host or " " in email:
        raise ProblemError(422, "email", "Enter your email address", "Go back and try again.")
    if not throttled(ctx.conn, f"free:{email}", 3, 60):
        with transaction(ctx.conn):
            member_id, _new = find_or_create(ctx.conn, email, "", "free")
            member = ctx.conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
            billing.take_free(ctx.conn, price, member_id)
            send_link(ctx.conn, member, ctx.business, ctx.url, f"{price['name']} is in your library.", f"Your {price['name']} is ready",
                      after=courses.groups_words(ctx.conn, price["product_id"]))  # fmt: skip
    return ctx.page("thanks.html", free=True, checking=False, email="")


@routes.get("/thanks")
def thanks(ctx: C) -> Response:
    return ctx.page("thanks.html", free=False, checking=False, email="")


def _hidden(email: str) -> str:
    """Enough of an address for its owner to know it: s…e@example.com."""
    local, _, host = email.partition("@")
    return f"{local[:1]}…{local[-1:] if len(local) > 2 else ''}@{host}" if host else ""


@routes.get("/paypal/return")
def paypal_return(ctx: C, sale: str = "") -> Response:
    """Back from PayPal. (It takes the payment, so it changes something, but only what the buyer has
    just agreed to at PayPal, and only once.)"""
    if throttled(ctx.conn, f"paypal:{visitor_ip(ctx.request)}", 60, 60):
        raise ProblemError(429, "slow-down", "Too many tries", "Wait a while, then try again.")
    at = billing.Place(ctx.conn, ctx.business, ctx.url, ctx.where.app_url)
    try:
        now = paypal.finish(at, sale)
    except paypal.PayPalError:  # it's tried again every few minutes
        return ctx.page("thanks.html", free=False, checking=True, email="")
    if now["status"] in ("started", "failed"):
        price = billing.price_row(ctx.conn, now["price_id"])
        return ctx.go(f"/buy/{price['slug']}?said=refused" if price is not None else "/")
    who = ctx.conn.execute("SELECT email FROM members WHERE id = ?", (now["member_id"] or "",)).fetchone()
    return ctx.page(
        "thanks.html", free=False, checking=now["status"] == "pending", email=_hidden(who["email"]) if who else ""
    )


@routes.post("/paypal/webhook")
async def paypal_webhook(ctx: C, request: Request) -> Response:
    return await run_in_threadpool(_paypal_hear, ctx, dict(request.headers), await request.body())


def _paypal_hear(ctx: C, headers: dict[str, str], payload: bytes) -> Response:
    try:
        event = paypal.genuine(paypal.paypal_settings(ctx.conn), headers, payload)
        if event is None:
            return Response("Not from PayPal", 400)
        paypal.hear(billing.Place(ctx.conn, ctx.business, ctx.url, ctx.where.app_url), event)
    except paypal.PayPalError:
        return Response("Try again", 503)
    return Response(status_code=204)


@routes.post("/billing")
def manage(ctx: C, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    if not member["stripe_customer"]:
        return ctx.go("/account")
    return RedirectResponse(billing.portal_session(ctx.conn, member, ctx.url), 303)


@routes.post("/stripe/webhook")
async def stripe_webhook(ctx: C, request: Request) -> Response:
    payload = await request.body()
    secret = billing.stripe_settings(ctx.conn).webhook_secret
    if not billing.check_signature(payload, request.headers.get("stripe-signature", ""), secret):
        return Response("Bad signature", 400)
    await run_in_threadpool(
        billing.hear, billing.Place(ctx.conn, ctx.business, ctx.url, ctx.where.app_url), billing.parse(payload)
    )
    return Response(status_code=204)


@routes.post("/stripe/connect")
async def stripe_connect(ctx: C, request: Request) -> Response:
    """Hosted: Stripe reports every connected business's sales to this one address. Its signature says
    it's Stripe, and the report says whose it is; whose address it came to doesn't matter."""
    payload = await request.body()
    if not billing.check_signature(
        payload, request.headers.get("stripe-signature", ""), os.environ.get("MEMBERS_STRIPE_CONNECT_SECRET", "")
    ):
        return Response("Bad signature", 400)
    event = billing.parse(payload)
    row = ctx.main.execute(
        "SELECT account_id FROM stripe_accounts WHERE connected_id = ?", (event.get("account", ""),)
    ).fetchone()
    if row is not None:
        await run_in_threadpool(_hear_for, ctx, row["account_id"], event)
    return Response(status_code=204)


def _hear_for(ctx: C, account_id: str, event: dict[str, Any]) -> None:
    where = tenancy.place(ctx.settings, account_id)
    conn = connect(where.database_path)
    try:
        business = tenancy.get(ctx.main, account_id)["name"] or "Members"
        billing.hear(billing.Place(conn, business, home_url(ctx.settings, where), where.app_url), event)
        if event.get("type") == "account.updated":
            billing.refresh(conn)
    finally:
        conn.close()
