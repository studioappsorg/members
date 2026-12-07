"""The member area's pages."""

from __future__ import annotations

from typing import Annotated

from fastapi import Form
from fastapi.responses import Response

from .. import access, audit
from ..accounts import token_hash
from ..db import now, transaction
from ..errors import ProblemError
from . import (
    COOKIE,
    C,
    Csrf,
    check_code,
    routes,
    save_zone,
    send_code,
    start_session,
    throttled,
    visitor_ip,
)

Text = Annotated[str, Form(max_length=400)]


@routes.get("/")
def library(ctx: C) -> Response:
    member = ctx.need()
    held = access.holdings(ctx.conn, member["id"])
    mine = [h for h in held if h["state"] == "active"]
    return ctx.page(
        "library.html",
        memberships=[h for h in mine if h["type"] == "membership" and not h["permanent"]],
        purchases=[h for h in mine if not (h["type"] == "membership" and not h["permanent"])],
        past=[h for h in held if h["state"] == "ended"],
    )


@routes.get("/signin")
def signin(ctx: C, next: str = "") -> Response:
    if ctx.member is not None:
        return ctx.go("/")
    return ctx.page("signin.html", next=next)


@routes.post("/signin")
def ask_code(ctx: C, email: Text = "", next: Text = "") -> Response:
    email = email.strip().lower()
    if "@" not in email:
        return ctx.page("signin.html", 422, next=next, problem="Enter your email address.")
    too_many = throttled(ctx.conn, f"ip:{visitor_ip(ctx.request)}", 30, 60)
    too_many = throttled(ctx.conn, f"code:{email}", 5, 60) or too_many
    if too_many:
        return ctx.page("signin.html", 429, next=next, problem="Too many tries. Wait a while, then try again.")
    send_code(ctx, email)
    return ctx.page("code.html", email=email, next=next)


@routes.post("/code")
def use_code(ctx: C, email: Text = "", code: Text = "", next: Text = "", tz: Text = "") -> Response:
    email = email.strip().lower()
    if throttled(ctx.conn, f"try:{visitor_ip(ctx.request)}", 60, 60):
        return ctx.page("signin.html", 429, next=next, problem="Too many tries. Wait a while, then try again.")
    member_id = check_code(ctx, email, code)
    if member_id is None:
        problem = "That code isn't right, or it's too old. Check the newest email, or ask for another code."
        return ctx.page("code.html", 422, email=email, next=next, problem=problem)
    return start_session(ctx, member_id, next, tz)


@routes.get("/link/{token}")
def link(ctx: C, token: str) -> Response:
    row = ctx.conn.execute(
        "SELECT 1 FROM member_links WHERE token_hash = ? AND kind = 'signin' AND expires_at > ?",
        (token_hash(token), now()),
    ).fetchone()
    if row is None:
        if ctx.member is not None:
            return ctx.go("/")
        return ctx.page("signin.html", next="", problem="That link has been used or is too old. Sign in with a code.")
    return ctx.page("link.html", token=token)


@routes.post("/link/{token}")
def use_link(ctx: C, token: str, tz: Text = "") -> Response:
    with transaction(ctx.conn):
        row = ctx.conn.execute(
            "DELETE FROM member_links WHERE token_hash = ? AND kind = 'signin' AND expires_at > ? RETURNING member_id",
            (token_hash(token), now()),
        ).fetchone()
    if row is None:
        return ctx.go("/signin")
    return start_session(ctx, row["member_id"], "", tz)


@routes.get("/view/{token}")
def view_as(ctx: C, token: str) -> Response:
    """Staff looking at the member area as someone, read-only."""
    with transaction(ctx.conn):
        row = ctx.conn.execute(
            "DELETE FROM member_links WHERE token_hash = ? AND kind = 'view' AND expires_at > ?"
            " RETURNING member_id, by_name",
            (token_hash(token), now()),
        ).fetchone()
        if row is not None:
            audit.record(ctx.conn, None, "member", row["member_id"], f"viewed as member by {row['by_name']}")
    if row is None:
        raise ProblemError(404, "not-found", "That link has been used", "Press View as member again.")
    return start_session(ctx, row["member_id"], "", viewer=row["by_name"] or "staff")


@routes.post("/signout")
def signout(ctx: C, csrf: Csrf = "") -> Response:
    if ctx.member is not None and csrf == ctx.csrf:
        with transaction(ctx.conn):
            token = ctx.request.cookies.get(COOKIE, "")
            ctx.conn.execute("DELETE FROM member_sessions WHERE token_hash = ?", (token_hash(token),))
    response = ctx.go("/signin")
    response.delete_cookie(COOKIE, path=ctx.base)
    return response


@routes.post("/tz")
def zone(ctx: C, tz: Text = "", csrf: Csrf = "") -> Response:
    """The browser says where the member is (portal.js), whenever that's changed."""
    if ctx.member is not None and not ctx.viewer:
        member = ctx.change(csrf)
        with transaction(ctx.conn):
            save_zone(ctx.conn, member["id"], tz)
    return Response(status_code=204)


@routes.get("/account")
def account(ctx: C) -> Response:
    ctx.need()
    return ctx.page("account.html")


@routes.post("/account")
def save_account(ctx: C, name: Text = "", csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    with transaction(ctx.conn):
        ctx.conn.execute("UPDATE members SET name = ? WHERE id = ?", (" ".join(name.split())[:200], member["id"]))
    return ctx.go("/account")
