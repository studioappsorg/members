"""Questions other apps ask Members straight away, through StudioHub (its `answers`), and
Members asking other apps (`ask`).

Bookings asks, about a member by email:

- `credits.balance`: what they can book with.
- `credits.hold`: hold classes for a booking (`ref`) of a class on `at`. No member, or not enough,
  is a 409 `no-credit` listing the packs on sale that would do, with where to buy each.
- `credits.use`: the booking's held classes are spent (it happened, a late cancel, a no-show).
- `credits.return`: they come back (cancelled in time).

Each call is one transaction. Holding again for the same booking does nothing more, and using or
returning twice finds nothing the second time, so the hub or Bookings can retry safely.

Copyright (c) 2026 Gavin Melhuish
MIT License; see LICENSE in the project root.
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.request
from typing import Annotated, Any

from pydantic import EmailStr, Field, ValidationError

from . import access, credits
from .config import Settings
from .db import transaction
from .errors import ProblemError
from .schemas import Strict

CALLERS = ["bookings"]

GROUPS = ["groups"]

ANSWERS: list[dict[str, Any]] = [
    {"name": "access.check", "callers": GROUPS, "summary": "Whether someone has a product, for a paid group"},
    {"name": "lessons.find", "callers": GROUPS, "summary": "Lessons, to link one in a group's post"},
    {"name": "credits.balance", "callers": CALLERS, "summary": "What a member can book with"},
    {"name": "credits.hold", "callers": CALLERS, "summary": "Hold classes from a member's pack for a booking"},
    {"name": "credits.use", "callers": CALLERS, "summary": "A booking's held classes are spent"},
    {"name": "credits.return", "callers": CALLERS, "summary": "A booking's held classes come back"},
]

Kind = Annotated[str, Field(pattern=credits.KIND_PATTERN)]
Ref = Annotated[str, Field(min_length=1, max_length=200)]


class Who(Strict):
    email: EmailStr


class HasIt(Strict):
    email: EmailStr
    product: Annotated[str, Field(min_length=1, max_length=100)]
    """The product's id or web name."""


class FindLessons(Strict):
    q: Annotated[str, Field(max_length=100)] = ""
    limit: Annotated[int, Field(ge=1, le=50)] = 20


class Hold(Strict):
    email: EmailStr
    name: Annotated[str, Field(max_length=200)] = ""
    kind: Kind = "class"
    count: Annotated[int, Field(ge=1, le=20)] = 1
    ref: Ref
    at: Annotated[str, Field(min_length=10, max_length=40)]
    """When the class starts (UTC): the classes must still be good then."""
    detail: Annotated[str, Field(max_length=200)] = ""
    """What it's for, as the member's history shows it: "Vinyasa, Thu 18 Dec 5:30 pm"."""


class Settle(Strict):
    ref: Ref
    note: Annotated[str, Field(max_length=300)] = ""


def _member(conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM members WHERE lower(email) = lower(?) AND deleted_at IS NULL", (email,)
    ).fetchone()
    return row


def packs(conn: sqlite3.Connection, kind: str, portal_url: str) -> list[dict[str, Any]]:
    """What's on sale that gives this kind: for "you need a pack to book this"."""
    from .api.products import price_view

    out = []
    for p in conn.execute(
        "SELECT * FROM products WHERE status = 'live' AND credit_kind = ? AND (credits IS NOT NULL OR credits_unlimited = 1)"
        " ORDER BY credits_unlimited, credits",
        (kind,),
    ):
        prices = [price_view(r) for r in conn.execute(
            "SELECT * FROM prices WHERE product_id = ? AND active = 1 ORDER BY position, id", (p["id"],)
        )]  # fmt: skip
        if not prices:
            continue
        out.append({
            "name": p["name"], "summary": p["summary"], "credits": p["credits"],
            "unlimited": bool(p["credits_unlimited"]),
            "price": {k: prices[0][k] for k in ("kind", "amount", "currency", "interval", "access_days")},
            "url": f"{portal_url}/buy/{p['slug']}",
        })  # fmt: skip
    return out


def _parse(model: type[Strict], body: dict[str, Any]) -> Any:
    try:
        return model.model_validate(body)
    except ValidationError as exc:
        raise ProblemError(422, "bad-question", "The question isn't valid", str(exc)[:300]) from exc


def answer(conn: sqlite3.Connection, name: str, body: dict[str, Any], caller: str, portal_url: str) -> dict[str, Any]:
    """Answer `name` for `caller` (an app's slug, from the hub's signed `from`)."""
    declared = next((a for a in ANSWERS if a["name"] == name), None)
    if declared is None:
        raise ProblemError(404, "not-found", f"Members doesn't answer {name}")
    if caller not in declared["callers"]:
        raise ProblemError(403, "not-allowed", f"Members doesn't answer {name} for {caller or 'that app'}")
    by = caller.capitalize()
    if name == "access.check":
        # Groups opening a paid group: any access counts, paid or free (Groups design §11.2).
        ask = _parse(HasIt, body)
        row = conn.execute("SELECT id FROM products WHERE id = ? OR slug = ?", (ask.product, ask.product)).fetchone()
        if row is None:
            raise ProblemError(422, "no-product", "There's no such product", ask.product)
        member = _member(conn, str(ask.email))
        return {"has_access": member is not None and access.can_use(conn, member["id"], [row["id"]])}
    if name == "lessons.find":
        # Groups' "Link a lesson": published courses' lessons. The link opens the lesson in the
        # member area, which decides whether each reader may see it.
        ask = _parse(FindLessons, body)
        words = f"%{ask.q.strip().lower()}%"
        rows = conn.execute(
            "SELECT l.id, l.title, p.title AS course FROM lessons l JOIN modules m ON m.id = l.module_id"
            " JOIN programmes p ON p.id = m.programme_id WHERE p.published = 1"
            " AND (lower(l.title) LIKE ? OR lower(p.title) LIKE ?) ORDER BY p.title, m.position, l.position LIMIT ?",
            (words, words, ask.limit),
        ).fetchall()
        return {"lessons": [{"id": r["id"], "title": r["title"], "course": r["course"],
                             "url": f"{portal_url}/lesson/{r['id']}"} for r in rows]}  # fmt: skip
    if name == "credits.balance":
        who = _parse(Who, body)
        member = _member(conn, who.email)
        return {"member": member is not None,
                "lines": credits.for_member(conn, member["id"]) if member is not None else []}  # fmt: skip
    if name == "credits.hold":
        hold = _parse(Hold, body)
        with transaction(conn):
            member = _member(conn, hold.email)
            try:
                if member is None:
                    raise credits.NoCredit(hold.kind)
                done = credits.hold(conn, member["id"], hold.kind, hold.ref, count=hold.count, at=hold.at,
                                    detail=hold.detail, by=by)  # fmt: skip
            except credits.NoCredit as exc:
                raise ProblemError(
                    409, "no-credit", exc.title,
                    f"{hold.email} has no {credits.label(hold.kind)} to use for this." if member is None else exc.detail,
                    member=member is not None, packs=packs(conn, hold.kind, portal_url),
                ) from exc  # fmt: skip
        return {"held": done["held"], "lines": credits.for_member(conn, member["id"])}
    settle = _parse(Settle, body)
    with transaction(conn):
        if name == "credits.use":
            n = credits.use(conn, settle.ref, settle.note, by=by)
        else:
            n = credits.give_back(conn, settle.ref, settle.note, by=by)
    return {"done": n}


# ---------------------------------------------------------------------------
# Asking other apps


class AskError(Exception):
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        super().__init__(f"{status}: {body.get('title', '')}")
        self.status, self.body = status, body


def ask(settings: Settings, account: str, app: str, name: str, body: dict[str, Any]) -> dict[str, Any]:
    """Ask another app (through the hub) and return its answer. Raises AskError for a "no" (409,
    422, 404) or when it can't be asked (status 0: not behind the hub; 502/503: no answer)."""
    if not (settings.hub_url and settings.app_credential):
        raise AskError(0, {"title": "Not behind StudioHub"})
    request = urllib.request.Request(
        f"{settings.hub_url}/_hub/api/apps/members/accounts/{account}/ask/{app}/{name}",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.app_credential}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # the hub's internal address
            reply = response.read()
            return dict(json.loads(reply)) if reply.strip() else {}
    except urllib.error.HTTPError as exc:
        try:
            problem = json.loads(exc.read() or b"{}")
        except ValueError:
            problem = {}
        raise AskError(exc.code, problem if isinstance(problem, dict) else {}) from exc
    except (OSError, ValueError) as exc:
        raise AskError(503, {"title": f"Couldn't reach {app}", "detail": str(exc)[:200]}) from exc
