"""Running behind StudioHub (STUDIO_HUB=on).

StudioHub signs people in, says which apps they may open and with what role, and sends every
request for Members through its gateway (the shared Caddy) at STUDIO_BASE_PATH, /members. The
gateway adds X-Studio-* headers saying which account and person a request is for. Here Members:

- believes those headers only from the gateway (STUDIO_GATEWAY_IPS);
- keeps each hub account as an account here with the hub's id, its data in the hub account's
  folder, `<data>/<account>/members/` (its database and backups), made the first time it's
  needed; logins, sessions and API keys stay in the app's folder, `<data>/_apps/members/`;
- knows people by the hub's id, adding anyone it hasn't met yet as they arrive, with the hub's
  role for them: Owner or User;
- gives each person one Members session per account, kept by the server and never sent to the
  browser, so the rest of the app (the security token included) works as it does alone;
- leaves logging in, passwords, adding or removing people and making accounts to the hub;
- lets customers reach the member area with nobody signed in to the hub (`/my/`): the hub's
  gateway reads it from the manifest's `public_paths`, and sends only the account;
- lets scripts and the other Studio apps call `/api/v1/` with one of the account's API keys;
- answers the hub's own calls at /_studio/..., which the gateway never lets a browser reach,
  checking the hub's signed token (EdDSA, keys from the hub's /.well-known/jwks.json).

The worker (email, reminders, access that ends) already goes through
every account in the main database in turn, so it needs nothing from here.

Without STUDIO_HUB nothing here is used, and Members runs exactly as before.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
from collections.abc import Awaitable, Callable, MutableMapping
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from typing import Annotated, Any
from urllib.parse import quote, unquote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from . import __version__, accounts, tenancy
from .automation import MANIFEST_ACTIONS
from .config import ACCOUNT_NAME, APP_FOLDER, Settings
from .db import connect, migrate_account, now, transaction
from .errors import ProblemError
from .hubevents import MANIFEST_EVENTS

log = logging.getLogger("members")

SLUG = APP_FOLDER
"""The app's name in the hub: its path, its folder in each account, and its tokens' audience."""

ROLES = [
    {"id": "owner", "name": "Owner"},
    {"id": "user", "name": "User"},
]

MANIFEST: dict[str, Any] = {
    "slug": SLUG,
    "name": "Members",
    "version": __version__,
    "contract": 2,
    "roles": ROLES,
    "default_role": "user",
    "port": 8080,
    # What works without a StudioHub sign-in: the member area. Members are customers, with a
    # sign-in of their own, and the hub never knows about them.
    "public_paths": ["/my/"],
    # Scripts and other apps (a report generator delivering a file) use an API key.
    "api_paths": ["/api/v1/"],
    # Contract 2: the shared business settings it uses (design §5; shared.py).
    "uses_settings": ["profile", "regional", "sending", "roles"],
    # Needs attention, and search everywhere (design §7.3, §7.4; home.py, search.py).
    "attention": True,
    "search": True,
    # What it tells the hub about, for the activity feed and automations (hubevents.py).
    "events": MANIFEST_EVENTS,
    # What automations can ask it to do (automation.py).
    "actions": MANIFEST_ACTIONS,
    # Figures for StudioHub's Home (design §7).
    "stats": [
        {"id": "members", "label": "Members", "format": "number", "link": f"/{SLUG}/members"},
        {"id": "new_members_week", "label": "New members this week", "format": "number", "link": f"/{SLUG}/members"},
        {
            "id": "taken_month",
            "label": "Taken this month",
            "format": "money",
            "link": f"/{SLUG}/dashboard",
            "roles": ["owner"],
        },
    ],
}

NO_LOCAL_PASSWORD = "!studiohub"
"""What's kept as the password of someone who signs in with StudioHub: no password matches it."""

ACCOUNT_ID = re.compile(r"^acc_[A-Za-z0-9]{1,36}$")
SESSION_KEY = "hub_session_key"

HUB_ACCOUNT: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar("hub_account", default=None)
"""The account the gateway named for this request: (its username, its id)."""

ASGIApp = Callable[[MutableMapping[str, Any], Any, Any], Awaitable[None]]


def role_here(hub_role: str) -> str:
    """The hub's role as Members's: owner, or user."""
    return "owner" if hub_role == "owner" else "user"


def _hub_role(role: str) -> str:
    return "owner" if role == "owner" else "user"


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def current_account_id() -> str | None:
    named = HUB_ACCOUNT.get()
    return named[1] if named else None


def check_account(settings: Settings, account_id: str | None) -> None:
    """Behind StudioHub, a request only ever works in the account the gateway named: an API key,
    a session or an address naming another one is answered as if it didn't exist."""
    if not settings.hub:
        return
    if account_id is None or account_id != current_account_id():
        raise ProblemError(404, "no-account", "No such account", "That belongs to another account.")


# ---------------------------------------------------------------------------
# Accounts: the hub's, each with its folder


_ready: set[tuple[str, str, str]] = set()
"""(main database, account, id) set up in this process."""
_ready_lock = threading.Lock()


def _main(settings: Settings) -> sqlite3.Connection:
    return connect(settings.database_path)


def _get_setting(main: sqlite3.Connection, key: str) -> str | None:
    row = main.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else None


def _put_setting(main: sqlite3.Connection, key: str, value: str) -> None:
    main.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, now()),
    )


def ensure_account(settings: Settings, name: str, account_id: str, display_name: str = "") -> None:
    """The hub's account as an account here, with its folder and database made and migrated.
    A new account is named as the hub names it (or by its username) until an owner renames it.
    An account the hub has deleted and made again under the same username is a new account:
    the old one's row is let go of (its folder went with the hub's account)."""
    done = (str(settings.database_path), name, account_id)
    if done in _ready and not display_name:
        return
    if not ACCOUNT_NAME.match(name) or not ACCOUNT_ID.match(account_id):
        raise ProblemError(404, "no-account", "No such account", "Open Members from StudioHub.")
    with _ready_lock:
        if done in _ready and not display_name:
            return
        main = _main(settings)
        try:
            with transaction(main):
                row = main.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
                main.execute(
                    "UPDATE accounts SET hub_name = NULL, status = 'suspended' WHERE hub_name = ? AND id != ?",
                    (name, account_id),
                )
                if row is None:
                    main.execute(
                        "INSERT INTO accounts (id, name, created_at, created_by, hub_name) VALUES (?, ?, ?, NULL, ?)",
                        (account_id, display_name or name, now(), name),
                    )
                elif row["hub_name"] != name or (display_name and row["name"] == (row["hub_name"] or name)):
                    renamed = display_name if display_name and row["name"] == (row["hub_name"] or name) else row["name"]
                    main.execute("UPDATE accounts SET hub_name = ?, name = ? WHERE id = ?", (name, renamed, account_id))
        finally:
            main.close()
        tenancy.remember_hub_name(settings, account_id, name)
        where = settings.place(account_id, name)
        applied = migrate_account(settings, where.database_path, account_id)
        if applied:
            log.info("Account %s: applied migrations %s", name, ", ".join(applied))
        _ready.add(done)


def set_status(settings: Settings, account_id: str, status: str) -> None:
    main = _main(settings)
    try:
        with transaction(main):
            main.execute("UPDATE accounts SET status = ? WHERE id = ?", (status, account_id))
    finally:
        main.close()


def account_id_for(settings: Settings, name: str) -> str | None:
    """The id of the hub account with this username, if Members has met it."""
    main = _main(settings)
    try:
        row = main.execute("SELECT id FROM accounts WHERE hub_name = ?", (name,)).fetchone()
    finally:
        main.close()
    return str(row["id"]) if row else None


def _known_account(settings: Settings, name: str) -> str:
    if not ACCOUNT_NAME.match(name):
        raise ProblemError(404, "no-account", "No such account", None)
    found = account_id_for(settings, name)
    if found is None:
        raise ProblemError(404, "no-account", "Members isn't set up for that account yet", "Provision it first.")
    return found


# ---------------------------------------------------------------------------
# People


def upsert_user(main: sqlite3.Connection, account_id: str, hub_id: str, email: str, name: str, role: str) -> str:
    """Call inside a transaction. The person's login and their place in the account, made or
    brought up to date, and switched on. Someone in this account who logs in here with the same
    email (and isn't the hub's yet) is linked to the hub's id: their records stay theirs."""
    email = email.strip().lower()
    row = main.execute("SELECT * FROM users WHERE hub_user_id = ?", (hub_id,)).fetchone()
    if row is None:
        row = main.execute(
            "SELECT u.* FROM users u JOIN account_members m ON m.user_id = u.id"
            " WHERE u.email = ? AND u.hub_user_id IS NULL AND m.account_id = ?",
            (email, account_id),
        ).fetchone()
    if row is None:
        user_id = accounts.new_user_id()
        main.execute(
            "INSERT INTO users (id, email, name, password_hash, created_at, last_account_id, hub_user_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, email, name, NO_LOCAL_PASSWORD, now(), account_id, hub_id),
        )
    else:
        user_id = str(row["id"])
        wanted = (hub_id, email, name or row["name"], 1, account_id)
        if (row["hub_user_id"], row["email"], row["name"], row["active"], row["last_account_id"]) != wanted:
            main.execute(
                "UPDATE users SET hub_user_id = ?, email = ?, name = ?, active = 1, last_account_id = ? WHERE id = ?",
                (*wanted[:3], account_id, user_id),
            )
    if tenancy.role_of(main, user_id, account_id) != role:
        tenancy.add_member(main, account_id, user_id, role)
    return user_id


def switch_off(main: sqlite3.Connection, user_id: str) -> None:
    """Call inside a transaction. They can't open Members or get its emails; what they did still says so."""
    main.execute("UPDATE users SET active = 0 WHERE id = ?", (user_id,))
    main.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def _token(main: sqlite3.Connection, account_id: str, hub_id: str) -> str | None:
    key = _get_setting(main, SESSION_KEY)
    if not key:
        return None
    return "hub." + hmac.new(bytes.fromhex(key), f"{account_id}:{hub_id}".encode(), hashlib.sha256).hexdigest()


def _settled_token(
    main: sqlite3.Connection, account_id: str, hub_id: str, who: tuple[str, str, str], csrf: str
) -> str | None:
    """The session's cookie value if the person and their session are already as the gateway
    says (and the session isn't near its end), found without writing anything."""
    token = _token(main, account_id, hub_id)
    if token is None:
        return None
    email, name, role = who
    row = main.execute(
        "SELECT u.email, u.name, u.active, m.role FROM users u"
        " LEFT JOIN account_members m ON m.user_id = u.id AND m.account_id = ? WHERE u.hub_user_id = ?",
        (account_id, hub_id),
    ).fetchone()
    if row is None or (row["email"], row["role"], row["active"]) != (email, role, 1) or (name and row["name"] != name):
        return None
    session = main.execute(
        "SELECT csrf_token, expires_at, account_id FROM sessions WHERE token_hash = ?", (accounts.token_hash(token),)
    ).fetchone()
    if session is None or session["csrf_token"] != csrf or session["account_id"] != account_id:
        return None
    if datetime.fromisoformat(session["expires_at"]) < datetime.now(UTC) + timedelta(days=1):
        return None
    return token


def session_for(settings: Settings, account_id: str, headers: dict[str, str]) -> str | None:
    """The Members session for the person the gateway names: their login and session made or
    brought up to date. Returns the session's cookie value (which only ever travels inside the
    server), or None when nobody is signed in."""
    hub_id = headers.get("x-studio-user", "")
    if not hub_id:
        return None
    email = headers.get("x-studio-email", "").strip().lower()
    name = unquote(headers.get("x-studio-name", ""))
    role = role_here(headers.get("x-studio-role", "user"))
    csrf = headers.get("x-studio-csrf", "") or secrets.token_urlsafe(24)
    main = _main(settings)
    try:
        settled = _settled_token(main, account_id, hub_id, (email, name, role), csrf)
        if settled:
            return settled  # the usual case: nothing to write, so no write lock
        with transaction(main):
            user_id = upsert_user(main, account_id, hub_id, email, name, role)
            if not _get_setting(main, SESSION_KEY):
                _put_setting(main, SESSION_KEY, secrets.token_hex(32))
            token = _token(main, account_id, hub_id)
            assert token is not None
            hashed = accounts.token_hash(token)
            moment = datetime.now(UTC)
            expires = _iso(moment + accounts.SESSION_LIFETIME)
            row = main.execute("SELECT 1 FROM sessions WHERE token_hash = ?", (hashed,)).fetchone()
            if row is None:
                main.execute(
                    "INSERT INTO sessions (token_hash, user_id, account_id, csrf_token, created_at, expires_at,"
                    " last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (hashed, user_id, account_id, csrf, _iso(moment), expires, _iso(moment)),
                )
                main.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_iso(moment), user_id))
            else:
                main.execute(
                    "UPDATE sessions SET user_id = ?, account_id = ?, csrf_token = ?, expires_at = ?"
                    " WHERE token_hash = ?",
                    (user_id, account_id, csrf, expires, hashed),
                )
    finally:
        main.close()
    return token


# ---------------------------------------------------------------------------
# The gateway: only it may say who someone is


async def _send_problem(send: Any, status: int, kind: str, title: str, detail: str) -> None:
    """A problem response (RFC 9457) from the ASGI layers, before FastAPI's handlers."""
    body = {"type": f"https://getstudioapps.com/problems/{kind}", "title": title, "status": status, "detail": detail}
    await send(
        {"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/problem+json")]}
    )
    await send({"type": "http.response.body", "body": json.dumps(body).encode()})


def _studio_path(path: str) -> bool:
    return path == "/_studio" or path.startswith("/_studio/")


class GatewayOnly:
    """Outermost layer. Requests must come from the gateway, except the hub's own calls to
    /_studio/ (which carry its signed token) and the health check (Docker's, from inside)."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.gateway_ips = settings.gateway_ips
        self.health = f"{settings.prefix}/api/v1/health"

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path: str = scope.get("path", "")
        peer = (scope.get("client") or ("", 0))[0]
        if _studio_path(path) or path == self.health or peer in self.gateway_ips:
            return await self.app(scope, receive, send)
        await _send_problem(
            send, 403, "not-through-gateway", "Open Members from StudioHub", "Members is behind StudioHub here."
        )
        return None


# What the hub does instead: logging in and out, passwords, your name, adding, changing or
# removing people, and making, opening, suspending or listing accounts. Paths are the API's own,
# after /api/v1.
_HUB_DOES = [
    (frozenset({"POST", "PUT", "PATCH", "DELETE"}), re.compile(r"^/auth/(setup|login|logout|password|me)$")),
    (frozenset({"POST", "PATCH", "PUT", "DELETE"}), re.compile(r"^/users(/.*)?$")),
    (frozenset({"POST"}), re.compile(r"^/accounts$")),
    (frozenset({"GET", "POST", "PATCH", "PUT", "DELETE"}), re.compile(r"^/accounts/all$")),
    (frozenset({"POST", "PATCH", "PUT", "DELETE"}), re.compile(r"^/accounts/acc_[^/]+(/.*)?$")),
]


def hub_does(method: str, api_path: str) -> bool:
    return any(method in methods and pattern.match(api_path) for methods, pattern in _HUB_DOES)


def _strip_sign_in_cookie(raw: str) -> str:
    """The browser's cookies without Members's own sign-in one (the hub signs people in)."""
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(raw)
    except Exception:
        return ""
    return "; ".join(f"{k}={m.coded_value}" for k, m in jar.items() if k != accounts.SESSION_COOKIE)


class HubScope:
    """Inside the gateway check: every request (but the hub's own calls) is for the account the
    gateway names, as the person it names, if any."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.prefix = settings.prefix

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path: str = scope.get("path", "")
        own = path.removeprefix(self.prefix) if path.startswith(self.prefix + "/") or path == self.prefix else ""
        if _studio_path(path) or own == "/api/v1/health" or not own:
            return await self.app(scope, receive, send)
        if own.startswith("/api/v1/") and hub_does(scope.get("method", "GET"), own.removeprefix("/api/v1")):
            await _send_problem(
                send, 409, "managed-by-studiohub", "Managed in StudioHub",
                "Signing in, passwords, people and accounts are looked after in StudioHub.",
            )  # fmt: skip
            return None
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        name = headers.get("x-studio-account", "")
        account_id = headers.get("x-studio-account-id", "")
        if not ACCOUNT_NAME.match(name) or not ACCOUNT_ID.match(account_id):
            await _send_problem(send, 404, "no-account", "No account", "Open Members from StudioHub.")
            return None
        await run_in_threadpool(ensure_account, self.settings, name, account_id)
        token = None
        if not headers.get("authorization"):
            token = await run_in_threadpool(session_for, self.settings, account_id, headers)
        cookies = _strip_sign_in_cookie(headers.get("cookie", ""))
        if token:
            ours = f"{accounts.SESSION_COOKIE}={token}"
            cookies = f"{cookies}; {ours}" if cookies else ours
        raw = [(k, v) for k, v in scope.get("headers", []) if k.lower() != b"cookie"]
        if cookies:
            raw.append((b"cookie", cookies.encode("latin-1")))
        reset = HUB_ACCOUNT.set((name, account_id))
        try:
            await self.app(dict(scope, headers=raw), receive, send)
        finally:
            HUB_ACCOUNT.reset(reset)
        return None


# ---------------------------------------------------------------------------
# The hub's signed calls


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _get_json(url: str, credential: str = "") -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if credential:
        headers["Authorization"] = f"Bearer {credential}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:  # the hub's internal address
        data: dict[str, Any] = json.loads(response.read())
        return data


class HubKeys:
    """The hub's public keys, fetched from its /.well-known/jwks.json and fetched again when a
    token names a key not seen yet (at most once a minute)."""

    def __init__(self, hub_url: str) -> None:
        self.hub_url = hub_url
        self.keys: dict[str, Ed25519PublicKey] = {}
        self._fetched_at = -60.0

    def key(self, kid: str) -> Ed25519PublicKey | None:
        if kid not in self.keys and time.monotonic() - self._fetched_at > 60:
            self._fetched_at = time.monotonic()
            try:
                document = _get_json(f"{self.hub_url}/.well-known/jwks.json")
                self.keys = {
                    k["kid"]: Ed25519PublicKey.from_public_bytes(_unb64(k["x"]))
                    for k in document.get("keys", [])
                    if k.get("kty") == "OKP" and k.get("crv") == "Ed25519"
                }
            except Exception:
                log.warning("Couldn't fetch StudioHub's keys from %s", self.hub_url, exc_info=True)
        return self.keys.get(kid)

    def verify(self, token: str) -> dict[str, Any]:
        try:
            head, body, signature = token.split(".")
            header = json.loads(_unb64(head))
            claims: dict[str, Any] = json.loads(_unb64(body))
        except ValueError as exc:
            raise ProblemError(401, "bad-token", "Not a StudioHub token") from exc
        key = self.key(str(header.get("kid", ""))) if header.get("alg") == "EdDSA" else None
        if key is None:
            raise ProblemError(401, "bad-token", "Unknown signing key")
        try:
            key.verify(_unb64(signature), f"{head}.{body}".encode())
        except InvalidSignature as exc:
            raise ProblemError(401, "bad-token", "Bad signature") from exc
        if not isinstance(claims.get("exp"), int) or claims["exp"] < time.time() - 5:
            raise ProblemError(401, "bad-token", "Expired token")
        if claims.get("aud") != SLUG:
            raise ProblemError(401, "bad-token", "Token for another app")
        return claims


def report_started(settings: Settings, attempts: int = 12, wait: float = 5.0) -> None:
    """Tell the hub which version is running (best effort). Freshly installed, the app starts
    before the hub has stored its credential, so it tries for a minute."""
    if not settings.hub_url or not settings.app_credential:
        return
    body = json.dumps({"type": "started", "payload": {"version": __version__}}).encode()
    for attempt in range(attempts):
        request = urllib.request.Request(
            f"{settings.hub_url}/_hub/api/apps/{SLUG}/events",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.app_credential}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # the hub's internal address
                response.read()
            return
        except (OSError, ValueError):
            if attempt + 1 < attempts:
                time.sleep(wait)
    log.info("Couldn't tell StudioHub this version started; carrying on")


class UserDocument(BaseModel):
    """What the hub sends for a person (SCIM-style names)."""

    model_config = ConfigDict(extra="ignore")
    id: Annotated[str, Field(min_length=1, max_length=100)]
    userName: Annotated[str, Field(min_length=3, max_length=320)]  # SCIM's name for it
    name: dict[str, str] = Field(default_factory=dict)
    active: bool = True
    role: str = "user"


class Provision(BaseModel):
    model_config = ConfigDict(extra="ignore")
    account_id: Annotated[str, Field(min_length=5, max_length=40)]
    name: Annotated[str, Field(max_length=200)] = ""
    """The account's display name, when the hub sends it ("Acme Clinic" for acme-clinic)."""


class SharedSettings(BaseModel):
    """What `PUT /_studio/accounts/{a}/settings` carries (StudioHub's business.document)."""

    model_config = ConfigDict(extra="ignore")
    version: int
    settings: dict[str, dict[str, Any]] = Field(default_factory=dict)
    mail_through_hub: bool = True


class Revoke(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str = ""


# ---------------------------------------------------------------------------
# The business settings the hub holds for every app (shared.py)


def apply_settings(settings: Settings, account_id: str, document: dict[str, Any]) -> list[str]:
    from . import shared

    main = _main(settings)
    conn = connect(tenancy.place(settings, account_id).database_path)
    try:
        return shared.apply(main, conn, account_id, document)
    finally:
        conn.close()
        main.close()


def pull_settings(settings: Settings) -> int:
    """Ask the hub for each account's settings, sending the last version seen (design §5.2).
    Returns how many accounts had something new."""
    from . import shared

    if not settings.hub_url or not settings.app_credential:
        return 0
    main = _main(settings)
    try:
        places = [(p, tenancy.get(main, p.account_id)["hub_name"]) for p in tenancy.active_places(main, settings)]
    finally:
        main.close()
    pulled = 0
    for where, name in places:
        try:
            conn = connect(where.database_path)
            try:
                seen = shared.store(conn).hub_version()
            finally:
                conn.close()
            query = f"?version={seen}" if seen is not None else ""
            answer = _get_json(
                f"{settings.hub_url}/_hub/api/apps/{SLUG}/accounts/{quote(name)}/settings{query}",
                settings.app_credential,
            )
            if answer.get("changed"):
                apply_settings(settings, where.account_id, answer)
                pulled += 1
        except Exception:
            log.warning("Couldn't get %s's settings from StudioHub", name, exc_info=True)
    return pulled


def keep_settings_current(settings: Settings, stop: threading.Event, every: float = 3600) -> None:
    while True:
        try:
            pull_settings(settings)
        except Exception:
            log.warning("Couldn't get settings from StudioHub", exc_info=True)
        if stop.wait(every):
            return


def stats(settings: Settings, account_id: str) -> dict[str, Any]:
    """Figures for StudioHub's Home, by the ids the manifest lists."""
    from .api.billing import month_start
    from .api.settings import general
    from .portal import money

    conn = connect(tenancy.place(settings, account_id).database_path)
    try:
        week = _iso(datetime.now(UTC) - timedelta(days=7))
        everyone = "SELECT COUNT(*) FROM members WHERE deleted_at IS NULL"
        currency = general(conn).currency
        taken = conn.execute(
            "SELECT COALESCE(SUM(amount - refunded), 0) FROM orders WHERE created_at >= ? AND currency = ?",
            (month_start(conn), currency),
        ).fetchone()[0]
        return {
            "members": conn.execute(everyone).fetchone()[0],
            "new_members_week": conn.execute(f"{everyone} AND created_at >= ?", (week,)).fetchone()[0],
            "taken_month": {"value": taken / 100, "text": money(taken, currency)},
        }
    finally:
        conn.close()


def studio_router(settings: Settings, keys: HubKeys) -> APIRouter:
    """/_studio/...: called by the hub on the internal network, never through the gateway."""
    router = APIRouter(prefix="/_studio", include_in_schema=False)

    def hub_call(authorization: Annotated[str | None, Header()] = None) -> dict[str, Any]:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if not token:
            raise ProblemError(401, "bad-token", "StudioHub's signed token is missing")
        return keys.verify(token)

    signed = [Depends(hub_call)]

    @router.get("/manifest")
    def manifest() -> dict[str, Any]:
        return MANIFEST

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @router.post("/accounts/{name}/provision", dependencies=signed)
    def provision(name: str, body: Provision) -> dict[str, Any]:
        if not ACCOUNT_ID.match(body.account_id):
            raise ProblemError(422, "bad-account", "Not an account id")
        ensure_account(settings, name, body.account_id, body.name.strip())
        set_status(settings, body.account_id, "active")
        return {"account": name, "provisioned": True}

    @router.post("/accounts/{name}/deprovision", status_code=204, dependencies=signed)
    def deprovision(name: str) -> Response:
        """Members is switched off for the account: its emails and reminders stop.
        Its data stays until the hub deletes the account."""
        found = account_id_for(settings, name) if ACCOUNT_NAME.match(name) else None
        if found:
            set_status(settings, found, "suspended")
        return Response(status_code=204)

    @router.put("/accounts/{name}/users/{user_id}", dependencies=signed)
    def put_user(name: str, user_id: str, body: UserDocument) -> dict[str, Any]:
        account_id = _known_account(settings, name)
        main = _main(settings)
        try:
            with transaction(main):
                local_id = upsert_user(
                    main, account_id, user_id, body.userName, body.name.get("formatted", ""), role_here(body.role)
                )
                if not body.active:
                    switch_off(main, local_id)
        finally:
            main.close()
        return {"id": local_id}

    @router.delete("/accounts/{name}/users/{user_id}", status_code=204, dependencies=signed)
    def delete_user(name: str, user_id: str) -> Response:
        """They no longer have Members: switched off, so what's theirs still says whose it is."""
        _known_account(settings, name)
        main = _main(settings)
        try:
            with transaction(main):
                row = main.execute("SELECT id, active FROM users WHERE hub_user_id = ?", (user_id,)).fetchone()
                if row is not None and row["active"]:
                    switch_off(main, row["id"])
        finally:
            main.close()
        return Response(status_code=204)

    @router.post("/accounts/{name}/sessions/revoke", status_code=204, dependencies=signed)
    def revoke(name: str, body: Revoke | None = None) -> Response:
        # The gateway checks every request with the hub, so nothing here outlives a sign-out;
        # this just drops the server-side session, which the next request makes again.
        if body and body.user_id:
            main = _main(settings)
            try:
                with transaction(main):
                    main.execute(
                        "DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE hub_user_id = ?)",
                        (body.user_id,),
                    )
            finally:
                main.close()
        return Response(status_code=204)

    @router.post("/accounts/{name}/sync", dependencies=signed)
    def sync(name: str) -> dict[str, Any]:
        """Bring the account's people in line with the hub's list."""
        if not settings.hub_url or not settings.app_credential:
            raise ProblemError(409, "no-hub", "STUDIO_HUB_URL and STUDIO_APP_CREDENTIAL aren't set")
        account_id = _known_account(settings, name)
        listed = _get_json(
            f"{settings.hub_url}/_hub/api/apps/{SLUG}/accounts/{quote(name)}/users", settings.app_credential
        )
        found = [UserDocument.model_validate(u) for u in listed.get("users", [])]
        main = _main(settings)
        try:
            with transaction(main):
                keep = {
                    upsert_user(main, account_id, p.id, p.userName, p.name.get("formatted", ""), role_here(p.role))
                    for p in found
                    if p.active
                }
                for row in main.execute(
                    "SELECT u.id FROM users u JOIN account_members m ON m.user_id = u.id"
                    " WHERE m.account_id = ? AND u.hub_user_id IS NOT NULL AND u.active = 1",
                    (account_id,),
                ).fetchall():
                    if row["id"] not in keep:
                        switch_off(main, row["id"])
        finally:
            main.close()
        return {"users": len(keep)}

    @router.get("/accounts/{name}/stats", dependencies=signed)
    def account_stats(name: str) -> dict[str, Any]:
        return {"stats": stats(settings, _known_account(settings, name))}

    def asking(claims: dict[str, Any], user: str, account_id: str) -> tuple[str | None, bool] | None:
        """Who the hub is asking for: their login here (None if they haven't opened Members yet)
        and whether they're an owner, as the signed token says. None for someone switched off."""
        hub_id = str(claims.get("user") or "")
        if not hub_id or (user and user != hub_id):
            raise ProblemError(400, "no-user", "Who's asking?", "The token names no person.")
        main = _main(settings)
        try:
            row = main.execute(
                "SELECT u.id, u.active FROM users u JOIN account_members m ON m.user_id = u.id"
                " WHERE u.hub_user_id = ? AND m.account_id = ?",
                (hub_id, account_id),
            ).fetchone()
        finally:
            main.close()
        if row is not None and not row["active"]:
            return None
        return (str(row["id"]) if row else None), claims.get("role") == "owner"

    @router.get("/accounts/{name}/attention")
    def account_attention(
        name: str,
        user: str = "",
        claims: dict[str, Any] = Depends(hub_call),  # noqa: B008  (a closure: Annotated can't name it)
    ) -> dict[str, Any]:
        """What needs this person's attention (home.py)."""
        from . import home

        account_id = _known_account(settings, name)
        who = asking(claims, user, account_id)
        if who is None:
            return {"items": []}
        conn = connect(tenancy.place(settings, account_id).database_path)
        try:
            return {"items": home.attention(conn, *who, settings.prefix)}
        finally:
            conn.close()

    @router.get("/accounts/{name}/search")
    def account_search(
        name: str,
        q: str = "",
        user: str = "",
        limit: int = 8,
        claims: dict[str, Any] = Depends(hub_call),  # noqa: B008  (a closure: Annotated can't name it)
    ) -> dict[str, Any]:
        """StudioHub's search everywhere (search.py)."""
        from . import search

        account_id = _known_account(settings, name)
        if asking(claims, user, account_id) is None:
            return {"results": []}
        conn = connect(tenancy.place(settings, account_id).database_path)
        try:
            return {"results": search.for_hub(conn, q[:200], settings.prefix, max(1, min(limit, 20)))}
        finally:
            conn.close()

    @router.post("/accounts/{name}/actions/{action}")
    def do_action(
        name: str,
        action: str,
        body: dict[str, Any],
        idempotency_key: Annotated[str, Header()] = "",
        claims: dict[str, Any] = Depends(hub_call),  # noqa: B008  (a closure: Annotated can't name it)
    ) -> dict[str, Any]:
        """An automation step (design §6.2), once per Idempotency-Key (hubactions.py)."""
        from . import hubactions

        account_id = _known_account(settings, name)
        main = _main(settings)
        try:
            tenancy.check_open(main, account_id)
        finally:
            main.close()
        where = tenancy.place(settings, account_id)
        conn = connect(where.database_path)
        try:
            return hubactions.perform(conn, where, idempotency_key, action, body, claims)
        finally:
            conn.close()

    @router.get("/accounts/{name}/settings", dependencies=signed)
    def get_settings(name: str) -> dict[str, Any]:
        """Members's own values, for the hub to offer when an account joins (design §5.4)."""
        from . import shared

        account_id = _known_account(settings, name)
        main = _main(settings)
        try:
            called = str(tenancy.get(main, account_id)["name"])
        finally:
            main.close()
        conn = connect(tenancy.place(settings, account_id).database_path)
        try:
            return {"settings": shared.offered(conn, called, name), "version": shared.store(conn).hub_version()}
        finally:
            conn.close()

    @router.put("/accounts/{name}/settings", dependencies=signed)
    def put_settings(name: str, body: SharedSettings) -> dict[str, Any]:
        """The hub's values, stored "from StudioHub" and used as Members's own."""
        return {"changed": apply_settings(settings, _known_account(settings, name), body.model_dump())}

    @router.get("/accounts/{name}/local-users", dependencies=signed)
    def local_users(name: str) -> dict[str, Any]:
        """The account's people who log in with a Members password, for the hub to move over.
        Never their password hashes."""
        account_id = _known_account(settings, name)
        main = _main(settings)
        try:
            rows = main.execute(
                "SELECT u.id, u.email, u.name, m.role FROM users u JOIN account_members m ON m.user_id = u.id"
                " WHERE m.account_id = ? AND u.hub_user_id IS NULL AND u.active = 1 AND u.password_hash != ?"
                " ORDER BY m.created_at",
                (account_id, NO_LOCAL_PASSWORD),
            ).fetchall()
        finally:
            main.close()
        return {
            "data": [
                {"id": r["id"], "email": r["email"], "name": r["name"], "role": _hub_role(r["role"])} for r in rows
            ]
        }

    @router.delete("/accounts/{name}/local-users/{local_id}", status_code=204, dependencies=signed)
    def delete_local(name: str, local_id: str) -> Response:
        """They've chosen a StudioHub password: their Members password goes, their login stays
        (the hub links it by email the next time they open Members)."""
        account_id = _known_account(settings, name)
        main = _main(settings)
        try:
            with transaction(main):
                changed = main.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ? AND password_hash != ?"
                    " AND id IN (SELECT user_id FROM account_members WHERE account_id = ?)",
                    (NO_LOCAL_PASSWORD, local_id, NO_LOCAL_PASSWORD, account_id),
                ).rowcount
                if changed:
                    main.execute("DELETE FROM sessions WHERE user_id = ?", (local_id,))
        finally:
            main.close()
        return Response(status_code=204 if changed else 404)

    return router
