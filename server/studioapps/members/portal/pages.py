"""The member area's pages."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import Form
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from .. import access, audit, content, courses, credits, deliveries, sessions, storage
from ..accounts import token_hash
from ..db import now, transaction
from ..errors import ProblemError
from . import (
    COOKIE,
    C,
    Csrf,
    check_code,
    looks,
    routes,
    save_zone,
    send_code,
    staff_emails,
    start_session,
    throttled,
    visitor_ip,
)

Text = Annotated[str, Form(max_length=400)]


@routes.get("/library")
def library(ctx: C) -> Response:
    member = ctx.need()
    held = access.holdings(ctx.conn, member["id"])
    mine = [h for h in held if h["state"] == "active" and h["source"] != "delivery"]
    certs = ctx.conn.execute(
        "SELECT * FROM certificates WHERE member_id = ? AND revoked_at IS NULL ORDER BY issued_at DESC", (member["id"],)
    ).fetchall()
    return ctx.page(
        "library.html",
        certs=certs,
        reports=deliveries.mine(ctx.conn, member["id"]),
        credit_lines=credits.for_member(ctx.conn, member["id"]),
        memberships=[h for h in mine if h["type"] == "membership" and not h["permanent"]],
        purchases=[h for h in mine if not (h["type"] == "membership" and not h["permanent"])],
        past=[{**h, "renew": on_sale(ctx, h["product_id"])} for h in held if h["state"] == "ended"],
    )


def on_sale(ctx: C, product_id: str) -> bool:
    return bool(
        ctx.conn.execute(
            "SELECT 1 FROM prices pr JOIN products p ON p.id = pr.product_id"
            " WHERE p.id = ? AND p.status = 'live' AND pr.active = 1 AND pr.kind != 'free'",
            (product_id,),
        ).fetchone()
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
    response.delete_cookie(COOKIE, path=ctx.base or "/")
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
    member = ctx.need()
    orders = ctx.conn.execute(
        "SELECT o.*, p.name AS product FROM orders o JOIN products p ON p.id = o.product_id"
        " WHERE o.member_id = ? AND o.amount > 0 ORDER BY o.id DESC LIMIT 100",
        (member["id"],),
    ).fetchall()
    return ctx.page("account.html", orders=orders, looks=looks, mine=looks.chosen(member["look"]))


@routes.post("/account")
def save_account(ctx: C, name: Text = "", csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    with transaction(ctx.conn):
        ctx.conn.execute("UPDATE members SET name = ? WHERE id = ?", (" ".join(name.split())[:200], member["id"]))
    return ctx.go("/account")


@routes.post("/look")
def save_look(
    ctx: C,
    csrf: Csrf = "",
    look: Text = "",
    mode: Text = "",
    light: Text = "",
    dark: Text = "",
    accent: Text = "",
    custom: Text = "",
) -> Response:
    """The member's own look, from the account page: packed by look.js, or as a plain form."""
    member = ctx.change(csrf)
    if not look:
        chosen = custom.lstrip("#").lower() if accent == "custom" else accent
        look = f"{mode}.{light}.{dark}.{chosen}.{looks.stamp()}"
    if not looks.valid(look):
        raise ProblemError(422, "look", "That look isn't one of the choices")
    with transaction(ctx.conn):
        ctx.conn.execute("UPDATE members SET look = ? WHERE id = ?", (look, member["id"]))
    if ctx.request.headers.get("X-Requested-With") == "fetch":
        return Response(status_code=204)
    response = ctx.go("/account")
    response.set_cookie(
        looks.COOKIE, look, max_age=31536000, path="/", samesite="lax", secure=ctx.request.url.scheme == "https"
    )
    return response


# ---------------------------------------------------------------------------
# What a product opens


@routes.get("/p/{slug}")
def product(ctx: C, slug: str) -> Response:
    member = ctx.need()
    held = next((h for h in access.holdings(ctx.conn, member["id"]) if h["slug"] == slug), None)
    if held is None or held["state"] != "active":
        raise ProblemError(
            404, "not-found", "You don't have that", "It may have ended. Your library shows what's yours."
        )
    if held["source"] == "delivery":  # made for them: it's in the library itself
        return ctx.go("/library")
    pid = held["product_id"]
    collections = []
    for c in ctx.conn.execute(
        "SELECT c.* FROM unlocks u JOIN collections c ON c.id = u.target_id"
        " WHERE u.product_id = ? AND u.kind = 'collection' ORDER BY u.position",
        (pid,),
    ).fetchall():
        items = ctx.conn.execute(
            "SELECT id, title FROM items WHERE collection_id = ? AND status = 'published' ORDER BY position, id",
            (c["id"],),
        ).fetchall()
        collections.append((c, items))
    files = content.files_for(
        ctx.conn, "SELECT target_id FROM unlocks WHERE product_id = ? AND kind = 'file' ORDER BY position", pid
    )
    about = ctx.conn.execute("SELECT description FROM products WHERE id = ?", (pid,)).fetchone()["description"]
    ids = [r[0] for r in ctx.conn.execute(
        "SELECT target_id FROM unlocks WHERE product_id = ? AND kind = 'programme' ORDER BY position", (pid,))]  # fmt: skip
    mine = [c for c in (courses.load(ctx.conn, i, member["id"]) for i in ids) if c is not None]
    series = [
        r[0] for r in ctx.conn.execute("SELECT target_id FROM unlocks WHERE product_id = ? AND kind = 'series'", (pid,))
    ]
    soon = [o for o in sessions.upcoming(ctx.conn, member["id"], 60) if o["series_id"] in series][:5]
    return ctx.page(
        "product.html", held=held, collections=collections, files=files, about=about, courses=mine, soon=soon,
        series=series, can_join=sessions.can_join,
    )  # fmt: skip


def _item(ctx: C, item_id: str) -> tuple[sqlite3.Row, list[sqlite3.Row]]:
    item = ctx.conn.execute("SELECT * FROM items WHERE id = ? AND status = 'published'", (item_id,)).fetchone()
    if item is None:
        raise ProblemError(404, "not-found", "Page not found")
    siblings = ctx.conn.execute(
        "SELECT id, title FROM items WHERE collection_id = ? AND status = 'published' ORDER BY position, id",
        (item["collection_id"],),
    ).fetchall()
    return item, siblings


@routes.get("/read/{item_id}")
def read(ctx: C, item_id: str) -> Response:
    member = ctx.need()
    item, siblings = _item(ctx, item_id)
    opens = content.unlocking(ctx.conn, "collection", item["collection_id"])
    if not access.can_use(ctx.conn, member["id"], opens):
        if item["preview"]:
            return ctx.go(f"/preview/{item_id}")
        return ctx.page("locked.html", 403, title=item["title"], within=content.product_names(ctx.conn, opens))
    at = next(n for n, s in enumerate(siblings) if s["id"] == item_id)
    files = content.files_for(ctx.conn, "SELECT file_id FROM item_files WHERE item_id = ?", item_id)
    return ctx.page(
        "read.html", item=item, files=files, collection=siblings,
        before=siblings[at - 1] if at else None, after=siblings[at + 1] if at + 1 < len(siblings) else None,
    )  # fmt: skip


@routes.get("/preview/{item_id}")
def preview(ctx: C, item_id: str) -> Response:
    """A page anyone may read, with no files and a way to join."""
    item, _ = _item(ctx, item_id)
    if not item["preview"]:
        return ctx.go(f"/read/{item_id}")
    return ctx.page(
        "read.html", item=item, files=[], preview=True, join=_join(ctx, "collection", item["collection_id"])
    )


def _join(ctx: C, kind: str, target_id: str) -> list[sqlite3.Row]:
    """Products on sale that open something."""
    return ctx.conn.execute(
        "SELECT DISTINCT p.* FROM unlocks u JOIN products p ON p.id = u.product_id AND p.status = 'live'"
        " WHERE u.kind = ? AND u.target_id = ? ORDER BY p.name",
        (kind, target_id),
    ).fetchall()


# ---------------------------------------------------------------------------
# Files


@routes.get("/download/{file_id}")
def download(ctx: C, file_id: str, view: bool = False) -> Response:
    member = ctx.need()
    version = content.current_version(ctx.conn, file_id)
    why = content.may_download(ctx.conn, member["id"], file_id) if version is not None else "That file isn't here."
    if version is None or why:
        raise ProblemError(403, "no-download", "You can't download that", why)
    if throttled(ctx.conn, f"download:{member['id']}", 200, 60):
        raise ProblemError(429, "slow-down", "That's a lot of downloads", "Wait a while, then try again.")
    if not ctx.viewer:
        with transaction(ctx.conn):
            ctx.conn.execute(
                "INSERT INTO downloads (member_id, file_id, version_id, at) VALUES (?, ?, ?, ?)",
                (member["id"], file_id, version["id"], now()),
            )
    return RedirectResponse(
        storage.link(ctx.conn, version, ctx.base, inline=view), 303, headers={"Cache-Control": "no-store"}
    )


@routes.get("/f/{token}")
def local_file(ctx: C, token: str) -> Response:
    """A file kept on this server, by a link that works for 15 minutes."""
    good = storage.check_link(ctx.conn, token)
    row = ctx.conn.execute("SELECT * FROM file_versions WHERE id = ?", (good[0],)).fetchone() if good else None
    if good is None or row is None:
        raise ProblemError(410, "link-ended", "That link has ended", "Open your library and press Download again.")
    return _send(ctx, row, good[1], "private, no-store")


def _send(ctx: C, row: sqlite3.Row, inline: bool, cache: str) -> Response:
    path = storage.local_path(ctx.where, row["key"])
    if not path.is_file():
        raise ProblemError(404, "not-found", "That file isn't here")
    inline = inline and row["content_type"] in storage.INLINE
    headers = {"Content-Disposition": storage.disposition(row["filename"], inline), "Cache-Control": cache}
    if not inline:
        headers["Content-Security-Policy"] = "sandbox"
    return FileResponse(path, media_type=row["content_type"], headers=headers)


@routes.get("/pic/{file_id}")
def picture(ctx: C, file_id: str) -> Response:
    """A picture in a page. Anyone may see these."""
    row = content.current_version(ctx.conn, file_id)
    if row is None or not row["public"]:
        raise ProblemError(404, "not-found", "No such picture")
    if row["storage"] == "s3":
        return RedirectResponse(
            storage.link(ctx.conn, row, ctx.base, True), 302, headers={"Cache-Control": "max-age=600"}
        )
    return _send(ctx, row, True, "public, max-age=86400")


@routes.post("/report/{delivery_id}/again")
def another_copy(ctx: C, delivery_id: str, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    with transaction(ctx.conn):
        row = next((d for d in deliveries.mine(ctx.conn, member["id"]) if d["id"] == delivery_id), None)
        if row is None:
            raise ProblemError(404, "not-found", "That isn't here")
        whole = ctx.conn.execute("SELECT * FROM deliveries WHERE id = ?", (delivery_id,)).fetchone()
        deliveries.want_again(ctx.conn, whole, ctx.where.app_url or ctx.settings.app_url, staff_emails(ctx))
    return ctx.go("/library")


@routes.get("/have/{slug}")
def have(ctx: C, slug: str) -> Response:
    """For a page on the same site (a members-only section in Pages): does whoever's looking have it?"""
    row = ctx.conn.execute("SELECT id FROM products WHERE slug = ?", (slug,)).fetchone()
    has = bool(ctx.member is not None and row is not None and access.can_use(ctx.conn, ctx.member["id"], [row["id"]]))
    return JSONResponse({"signed_in": ctx.member is not None, "has": has}, headers={"Cache-Control": "no-store"})


@routes.get("/my-data")
def my_data(ctx: C) -> Response:
    """Everything kept about the member, for them to keep."""
    from .. import privacy

    member = ctx.need()
    name = storage.disposition(f"{ctx.business} - my data.json", False)
    return JSONResponse(
        privacy.export(ctx.conn, member["id"]), headers={"Content-Disposition": name, "Cache-Control": "no-store"}
    )
