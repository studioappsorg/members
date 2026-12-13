"""The member area on a name of the business's own (StudioHub's app addresses, hub 0.13.0).

By default the member area is at the hub's address, `studio.swanriveryoga.com/members/my`. The
business can choose a name of its own instead, `members.swanriveryoga.com`, in Settings > Member
area. Members asks the hub for it, and the hub says how far it's got: waiting for the DNS record,
getting a certificate, live, or a problem. It tells Members again whenever that changes.

Once it's live:

- every link Members sends (sign-in emails, receipts, reminders, Bookings' pack links) uses it;
- pages opened at the old address go on to the same page there, so links already sent work;
- the member's sign-in cookie belongs to the new name.

Payment webhooks stay at the hub's address: Stripe and PayPal are told it once, and it keeps
working whatever the member area's name.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.request
from typing import Any, Literal
from urllib.parse import quote

from .config import Settings
from .db import now, transaction
from .errors import ProblemError

NAME = "members"
"""The address Members declares to the hub (hub.py MANIFEST)."""

KEY = "address"
"""Where the choice is kept, in the account's settings table."""

Status = Literal["", "waiting", "certificate", "live", "problem"]


def read(conn: sqlite3.Connection) -> dict[str, Any]:
    """{host, status, detail, record}: host "" when the member area is on the hub's address."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    data = json.loads(row["value"]) if row else {}
    return {
        "host": str(data.get("host", "")),
        "status": str(data.get("status", "")),
        "detail": str(data.get("detail", "")),
        "record": data.get("record") or None,
    }


def write(conn: sqlite3.Connection, value: dict[str, Any]) -> None:
    """Call inside a transaction."""
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (KEY, json.dumps(value), now()),
    )


def live_host(conn: sqlite3.Connection) -> str:
    """The member area's own name, once it answers securely; "" until then (or when there's none)."""
    saved = read(conn)
    return saved["host"] if saved["status"] == "live" else ""


def heard(conn: sqlite3.Connection, addresses: list[dict[str, Any]]) -> None:
    """What the hub says the account's names are (its PUT /addresses, or an answer to ours)."""
    ours = next((a for a in addresses if a.get("name") == NAME), None)
    with transaction(conn):
        if ours is None:
            write(conn, {})
        else:
            write(conn, {key: ours.get(key) for key in ("host", "status", "detail", "record")})


class HubError(ProblemError):
    pass


def _hub(settings: Settings, method: str, account: str, path: str, body: dict[str, Any] | None = None) -> Any:
    if not (settings.hub and settings.hub_url and settings.app_credential):
        raise HubError(409, "no-hub", "Only behind StudioHub",
                       "A name of your own for the member area comes with StudioHub 0.13.0 or later.")  # fmt: skip
    request = urllib.request.Request(
        f"{settings.hub_url}/_hub/api/apps/members/accounts/{quote(account)}/addresses{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.app_credential}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # the hub's internal address
            reply = response.read()
            return json.loads(reply) if reply.strip() else {}
    except urllib.error.HTTPError as exc:
        try:
            problem = json.loads(exc.read() or b"{}")
        except ValueError:
            problem = {}
        if exc.code == 404 and not problem.get("detail"):
            raise HubError(409, "hub-too-old", "StudioHub needs updating",
                           "A name of your own for the member area needs StudioHub 0.13.0 or later.") from exc  # fmt: skip
        raise HubError(exc.code if exc.code in (404, 409, 422) else 502, str(problem.get("code") or "hub"),
                       str(problem.get("title") or "StudioHub said no"), problem.get("detail")) from exc  # fmt: skip
    except (OSError, ValueError) as exc:
        raise HubError(502, "hub-unreachable", "Couldn't reach StudioHub", str(exc)[:200]) from exc


def choose(settings: Settings, conn: sqlite3.Connection, account: str, host: str) -> dict[str, Any]:
    """Ask the hub for `host`, and keep what it says."""
    answer = _hub(settings, "PUT", account, f"/{NAME}", {"host": host})
    heard(conn, [{**answer, "name": NAME}])
    return read(conn)


def check(settings: Settings, conn: sqlite3.Connection, account: str) -> dict[str, Any]:
    if not read(conn)["host"]:
        return read(conn)
    answer = _hub(settings, "POST", account, f"/{NAME}/check")
    heard(conn, [{**answer, "name": NAME}])
    return read(conn)


def drop(settings: Settings, conn: sqlite3.Connection, account: str) -> dict[str, Any]:
    """Back to the hub's address."""
    _hub(settings, "DELETE", account, f"/{NAME}")
    heard(conn, [])
    return read(conn)
