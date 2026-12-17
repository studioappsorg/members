"""The member area: what customers see, at /my/.

Pages are made on the server (Jinja, escaped by default), with one small script for the time zone,
so they're quick on a phone and need nothing installed. Members are customers: their sign-in (an
emailed code or link) has nothing to do with the staff's, and StudioHub never knows about them.

Every page opens with a `Ctx`: the business, its database, and the member signed in, if anyone is.
Behind StudioHub the gateway names the business. On its own, /my/ is the install's first account,
and any others are at /a/<account id>/my/.
"""

from __future__ import annotations

import hmac
import re
import secrets
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, PackageLoader
from markdown_it import MarkdownIt
from markupsafe import Markup

from .. import access, address, clock, content, mailout, tenancy
from ..accounts import token_hash
from ..api.settings import Portal, general, portal_settings
from ..config import Place, Settings
from ..db import connect, now, transaction
from ..errors import ProblemError

COOKIE = "mb_member"
SESSION_DAYS = 30
CODE_MINUTES = 10
CODE_TRIES = 5
HERE = Path(__file__).parent

routes = APIRouter(include_in_schema=False)
_markdown = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").enable("strikethrough")
env = Environment(
    loader=PackageLoader("studioapps.members.portal"), autoescape=True, trim_blocks=True, lstrip_blocks=True
)


def render_markdown(text: str) -> Markup:
    """Markdown as HTML. Raw HTML in it is shown as text, and unsafe links are dropped."""
    return Markup(_markdown.render(text or ""))


_PICTURE = re.compile(r'(<img src=")(pic/fil_[0-9A-Z]{26}")')


def with_pictures(html: Markup, base: str) -> Markup:
    """Pictures uploaded to a page are written pic/<file id>."""
    return Markup(_PICTURE.sub(rf"\1{base}/\2", html))


def money(amount: int, currency: str) -> str:
    if currency.upper() == "JPY":
        return f"¥{amount:,}"
    mark = {"AUD": "$", "NZD": "$", "USD": "$", "CAD": "$", "GBP": "£", "EUR": "€"}.get(currency.upper(), "")
    figure = f"{mark}{amount / 100:,.2f}".removesuffix(".00")
    return f"{figure} {currency.upper()}"


def home_url(settings: Settings, where: Place, own: bool = True) -> str:
    """The member area's public address, with no / at the end: its own name once that's live
    (address.py), unless `own` is False (payment webhooks, which stay at the hub's address)."""
    if not settings.hub:
        first = tenancy.places(settings)
        if first and first[0].account_id == where.account_id:
            return f"{settings.app_url}my"
    elif own and where.database_path.exists():
        conn = connect(where.database_path)
        try:
            host = address.live_host(conn)
        except sqlite3.OperationalError:  # before the account's database is made
            host = ""
        finally:
            conn.close()
        if host:
            return f"https://{host}"
    return where.public_base


class Moved(Exception):
    """A member area page opened at the hub's address once it has a name of its own."""

    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.url = url


class SignInNeeded(Exception):
    pass


class Ctx:
    def __init__(
        self, request: Request, main: sqlite3.Connection, conn: sqlite3.Connection, where: Place, base: str,
        inside: str | None = None,
    ):  # fmt: skip
        self.request, self.main, self.conn, self.where, self.base = request, main, conn, where, base
        self.inside = base if inside is None else inside
        """The member area's path as the app sees it ("/members/my"). Links use `base`: the same,
        except on the area's own name, where it's "" (the name's / is the area's /)."""
        self.settings: Settings = request.app.state.settings
        self.business: str = tenancy.get(main, where.account_id)["name"] or "Members"
        self.look: Portal = portal_settings(conn)
        self.general = general(conn)
        self.member: sqlite3.Row | None = None
        self.csrf = ""
        self.viewer = ""
        token = request.cookies.get(COOKIE, "")
        if token:
            row = conn.execute(
                "SELECT * FROM member_sessions WHERE token_hash = ? AND expires_at > ?", (token_hash(token), now())
            ).fetchone()
            if row is not None:
                self.member = conn.execute("SELECT * FROM members WHERE id = ?", (row["member_id"],)).fetchone()
                self.csrf, self.viewer = row["csrf"], row["viewer"]

    @property
    def url(self) -> str:
        return home_url(self.settings, self.where)

    @property
    def zone(self) -> ZoneInfo:
        return member_zone(self.conn, self.member)

    def need(self) -> sqlite3.Row:
        if self.member is None:
            raise SignInNeeded
        return self.member

    def change(self, csrf: str) -> sqlite3.Row:
        """For anything that changes something: signed in, from our own page, and not staff looking."""
        member = self.need()
        if self.viewer:
            raise ProblemError(403, "view-only", "You're looking as this member", "Nothing can be changed here.")
        if not hmac.compare_digest(csrf.encode(), self.csrf.encode()):
            raise ProblemError(403, "csrf", "That page was out of date", "Go back, reload it and try again.")
        return member

    # What pages show
    def day(self, value: str | None) -> str:
        if not value:
            return ""
        d = datetime.fromisoformat(value).astimezone(self.zone)
        return f"{d.day} {d:%b %Y}"

    def when(self, value: str) -> str:
        d = datetime.fromisoformat(value).astimezone(self.zone)
        hour = d.strftime("%I:%M %p").lstrip("0").lower()
        return f"{d:%a} {d.day} {d:%b}, {hour} {d:%Z}"

    def page(self, template: str, status: int = 200, **data: Any) -> HTMLResponse:
        body = env.get_template(template).render(
            ctx=self, base=self.base, look=self.look, business=self.business, member=self.member, csrf=self.csrf,
            money=money, embed=content.embed,
            markdown=lambda text: with_pictures(render_markdown(text), self.base), **data,
        )  # fmt: skip
        return HTMLResponse(body, status, headers=HEADERS)

    def go(self, path: str) -> RedirectResponse:
        return RedirectResponse(self.base + path, 303)

    @property
    def kind(self) -> str:
        """What the business sells first (Settings > Business): it shapes the home page and tabs."""
        from .. import business

        types = business.read(self.conn).types
        return types[0] if types else ""

    @property
    def tabs(self) -> list[tuple[str, str, str]]:
        """The member area's main tabs: (label, path, icon). Bottom tabs on a phone, a side list on
        a wider screen."""
        from .. import business

        types = business.read(self.conn).types
        tabs = [("Home", "/", "home")]
        if self.books:
            tabs.append(("Book", "/book", "book"))
        if "courses" in types or not types:
            tabs.append(("Sessions", "/sessions", "live"))
        if {"digital", "community"} & set(types) and not self.books:
            tabs.append(("Shop", "/shop", "shop"))
        tabs += [("Library", "/library", "library"), ("Account", "/account", "account")]
        return tabs

    @property
    def here(self) -> str:
        """This page's path inside the member area ("/", "/book/…")."""
        path = self.request.url.path
        return path[len(self.inside) :] or "/" if path.startswith(self.inside) else path

    def on(self, path: str) -> bool:
        return self.here == "/" if path == "/" else self.here == path or self.here.startswith(path + "/")

    @property
    def initial(self) -> str:
        if self.member is None:
            return ""
        return ((self.member["name"] or self.member["email"] or "?").strip()[:1] or "?").upper()

    @property
    def books(self) -> bool:
        """Members book classes here: behind StudioHub (with Bookings), for a business that sells
        classes."""
        from .. import business

        settings: Settings = self.request.app.state.settings
        return bool(settings.hub) and "classes" in business.read(self.conn).types


HEADERS = {
    "Cache-Control": "no-store",
    # Video players check which site they're on, so they're told (the site, never the page).
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; script-src 'self';"
        " frame-src 'self' https://player.vimeo.com https://www.youtube-nocookie.com https://iframe.mediadelivery.net;"
        " object-src 'none'; base-uri 'self'; frame-ancestors 'self';"
        " form-action 'self' https://checkout.stripe.com https://billing.stripe.com"
        " https://www.paypal.com https://www.sandbox.paypal.com"
    ),
}


def member_zone(conn: sqlite3.Connection, member: sqlite3.Row | None) -> ZoneInfo:
    """Where the member is, as their browser said; the business's, until it has."""
    if member is not None and member["timezone"]:
        try:
            return ZoneInfo(member["timezone"])
        except (KeyError, ValueError):
            pass
    return clock.zone(conn)


def _which(request: Request, main: sqlite3.Connection, settings: Settings) -> tuple[Place, str, str]:
    """Whose member area, the path links start with, and the path the app sees."""
    named = request.path_params.get("account_id")
    if settings.hub:
        from ..hub import current_account_id

        account_id = current_account_id()
        if named or account_id is None:
            raise ProblemError(404, "not-found", "Page not found")
        base = f"{settings.prefix}/my"
    elif named:
        account_id, base = tenancy.account_id_from(named), f"{settings.prefix}/a/{named}/my"
    else:
        first = tenancy.places(settings)
        if not first:
            raise ProblemError(404, "not-found", "Nothing here yet", "This site is still being set up.")
        account_id, base = first[0].account_id, f"{settings.prefix}/my"
    tenancy.check_open(main, account_id)
    where, inside = tenancy.place(settings, account_id), base
    if settings.hub:
        # On the area's own name (the hub's app addresses), its / is the area's /.
        if request.headers.get("x-studio-address"):
            base = ""
        elif request.method in ("GET", "HEAD"):
            moved_to = _moved(where, request, inside)
            if moved_to:
                raise Moved(moved_to)
    return where, base, inside


def _moved(where: Place, request: Request, inside: str) -> str:
    """Where a page opened at the hub's address is now, once the area has a live name of its own."""
    conn = connect(where.database_path)
    try:
        host = address.live_host(conn)
    finally:
        conn.close()
    if not host:
        return ""
    rest = request.url.path.removeprefix(inside) or "/"
    query = f"?{request.url.query}" if request.url.query else ""
    return f"https://{host}{rest}{query}"


def open_ctx(request: Request) -> Iterator[Ctx]:
    settings: Settings = request.app.state.settings
    request.state.portal = settings.prefix + "/my"
    request.state.inside = request.state.portal
    main = connect(settings.database_path)
    try:
        where, base, inside = _which(request, main, settings)
        request.state.portal, request.state.inside = base, inside
        conn = connect(where.database_path)
        try:
            yield Ctx(request, main, conn, where, base, inside)
        finally:
            conn.close()
    finally:
        main.close()


C = Annotated[Ctx, Depends(open_ctx)]
Csrf = Annotated[str, Form()]


def error_page(request: Request, status: int, title: str, detail: str) -> Response:
    html = env.get_template("error.html").render(title=title, detail=detail, base=request.state.portal)
    return HTMLResponse(html, status, headers=HEADERS)


def install(app: FastAPI, prefix: str) -> None:
    from . import booking, buying, installable, learning, pages  # noqa: F401  (they add their pages to `routes`)

    app.include_router(routes, prefix=f"{prefix}/my")
    app.include_router(routes, prefix=f"{prefix}/a/{{account_id}}/my")

    @app.exception_handler(SignInNeeded)
    async def _sign_in(request: Request, exc: SignInNeeded) -> Response:
        base, inside = request.state.portal, request.state.inside
        back = base + request.url.path.removeprefix(inside) if request.method == "GET" else ""
        return RedirectResponse(f"{base}/signin" + (f"?next={quote(back)}" if back else ""), 303)

    @app.exception_handler(Moved)
    async def _moved_on(request: Request, exc: Moved) -> Response:
        return RedirectResponse(exc.url, 308)


# ---------------------------------------------------------------------------
# Signing in


def visitor_ip(request: Request) -> str:
    settings: Settings = request.app.state.settings
    peer = request.client.host if request.client else ""
    if settings.hub and peer in settings.gateway_ips:
        forwarded = request.headers.get("x-forwarded-for", "")
        return forwarded.rsplit(",", 1)[-1].strip() or peer
    return peer


def throttled(conn: sqlite3.Connection, key: str, limit: int, minutes: int) -> bool:
    """Count one, and say whether there have been too many. Commits by itself."""
    with transaction(conn):
        conn.execute("DELETE FROM throttle WHERE at < ?", (access.utc_in(days=-1),))
        since = access.utc_in(minutes=-minutes)
        n = conn.execute("SELECT COUNT(*) FROM throttle WHERE key = ? AND at > ?", (key, since)).fetchone()[0]
        if n >= limit:
            return True
        conn.execute("INSERT INTO throttle (key, at) VALUES (?, ?)", (key, now()))
        return False


def make_link(conn: sqlite3.Connection, member_id: str, url: str, hours: int = 24) -> str:
    """A sign-in link for an email. Call inside a transaction. Opening it doesn't use it up (mail
    scanners open links): pressing Continue does."""
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO member_links (token_hash, member_id, kind, expires_at) VALUES (?, ?, 'signin', ?)",
        (token_hash(token), member_id, access.utc_in(hours=hours)),
    )
    return f"{url}/link/{token}"


def send_link(
    conn: sqlite3.Connection, member: sqlite3.Row, business: str, url: str, intro: str, subject: str, after: str = ""
) -> None:
    """Call inside a transaction. `after`: more to say below the link (a course's group, say)."""
    link = make_link(conn, member["id"], url)
    hello = f"Hello {member['name']}," if member["name"] else "Hello,"
    more = f"\n\n{after}" if after else ""
    mailout.queue(
        conn, member["email"], subject,
        f"{hello}\n\n{intro}\n\nOpen your library:\n{link}{more}\n\nThe link works for 24 hours. After that, sign in any"
        f" time with your email address at:\n{url}/\n\n{business}\n",
    )  # fmt: skip


def send_code(ctx: Ctx, email: str) -> None:
    row = ctx.conn.execute("SELECT * FROM members WHERE email = ?", (email,)).fetchone()
    if row is None:
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction(ctx.conn):
        ctx.conn.execute("DELETE FROM member_codes WHERE member_id = ?", (row["id"],))
        ctx.conn.execute(
            "INSERT INTO member_codes (member_id, code_hash, expires_at) VALUES (?, ?, ?)",
            (row["id"], token_hash(f"{row['id']}:{code}"), access.utc_in(minutes=CODE_MINUTES)),
        )
        mailout.queue(
            ctx.conn, email, f"{code} is your sign-in code for {ctx.business}",
            f"Your sign-in code is {code}\n\nIt works for {CODE_MINUTES} minutes. If you didn't ask for it, you can"
            f" ignore this email.\n\n{ctx.business}\n",
        )  # fmt: skip


def check_code(ctx: Ctx, email: str, code: str) -> str | None:
    """The member's id, if that's their code."""
    digits = re.sub(r"\D", "", code)
    from .. import demo

    published = demo.signin_code(ctx.conn)
    if published and hmac.compare_digest(digits, published):
        # A sample member on a demo account: the emailed code goes to the demo's mail sink.
        row = ctx.conn.execute("SELECT id FROM members WHERE email = ?", (email,)).fetchone()
        if row is not None and demo.is_demo_member(ctx.conn, row["id"]):
            return str(row["id"])
    with transaction(ctx.conn):
        row = ctx.conn.execute(
            "SELECT c.*, m.id AS mid FROM member_codes c JOIN members m ON m.id = c.member_id"
            " WHERE m.email = ? AND c.expires_at > ? AND c.attempts < ?",
            (email, now(), CODE_TRIES),
        ).fetchone()
        if row is None:
            return None
        if not hmac.compare_digest(row["code_hash"], token_hash(f"{row['mid']}:{digits}")):
            ctx.conn.execute("UPDATE member_codes SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
            return None
        ctx.conn.execute("DELETE FROM member_codes WHERE member_id = ?", (row["mid"],))
        return str(row["mid"])


def start_session(ctx: Ctx, member_id: str, to: str, tz: str = "", viewer: str = "") -> Response:
    token = secrets.token_urlsafe(32)
    life = timedelta(hours=1) if viewer else timedelta(days=SESSION_DAYS)
    with transaction(ctx.conn):
        ctx.conn.execute("DELETE FROM member_sessions WHERE expires_at < ?", (now(),))
        ctx.conn.execute("DELETE FROM member_links WHERE expires_at < ?", (now(),))
        ctx.conn.execute(
            "INSERT INTO member_sessions (token_hash, member_id, csrf, viewer, expires_at) VALUES (?, ?, ?, ?, ?)",
            (token_hash(token), member_id, secrets.token_urlsafe(24), viewer, access.iso(datetime.now(UTC) + life)),
        )
        if not viewer:
            ctx.conn.execute("UPDATE members SET last_seen_at = ? WHERE id = ?", (now(), member_id))
            save_zone(ctx.conn, member_id, tz)
    if not (to.startswith(ctx.base + "/") and "//" not in to and "\\" not in to):
        to = ctx.base + "/"
    response = RedirectResponse(to, 303)
    response.set_cookie(
        COOKIE, token, max_age=int(life.total_seconds()), path=ctx.base or "/", httponly=True, samesite="lax",
        secure=ctx.settings.secure_cookies,
    )  # fmt: skip
    return response


def save_zone(conn: sqlite3.Connection, member_id: str, tz: str) -> None:
    try:
        ZoneInfo(tz)
    except Exception:
        return
    conn.execute("UPDATE members SET timezone = ? WHERE id = ? AND timezone != ?", (tz, member_id, tz))


@routes.get("/static/{name}")
def static(name: str) -> Response:
    if name not in ("portal.css", "portal.js", "look.js"):
        raise ProblemError(404, "not-found", "Not found")
    return FileResponse(HERE / "static" / name, headers={"Cache-Control": "public, max-age=600"})


def path_base(settings: Settings, where: Place) -> str:
    """The member area's path on this host, for links made by the staff's side."""
    if not settings.hub:
        first = tenancy.places(settings)
        if not (first and first[0].account_id == where.account_id):
            return f"{settings.prefix}/a/{where.account_id}/my"
    return f"{settings.prefix}/my"


def staff_emails(ctx: Ctx) -> list[str]:
    """Where questions go: the support address, or else the owners."""
    if ctx.look.support_email:
        return [ctx.look.support_email]
    rows = ctx.main.execute(
        "SELECT u.email FROM users u JOIN account_members m ON m.user_id = u.id"
        " WHERE m.account_id = ? AND m.role = 'owner' AND u.active = 1",
        (ctx.where.account_id,),
    )
    return [r["email"] for r in rows]
