"""What StudioHub's automations can ask Members to do (contract 2 actions, design §6.2).

members.give_access    someone gets a product (and becomes a member, if they aren't one)
members.end_access     they no longer have it
members.check_access   whether they have it (Groups asks this before showing a private group)
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Annotated, Any

from pydantic import BaseModel, EmailStr, Field

from . import access
from .api.members import find_or_create
from .auth import Principal
from .config import Place
from .errors import ProblemError
from .schemas import Strict


class Which(Strict):
    email: EmailStr
    product: Annotated[str, Field(min_length=1, max_length=100)]


class Give(Which):
    name: Annotated[str, Field(max_length=200)] = ""
    days: Annotated[int, Field(ge=1, le=36500)] | None = None


def _product(conn: sqlite3.Connection, which: str) -> str:
    row = conn.execute("SELECT id FROM products WHERE id = ? OR slug = ?", (which, which)).fetchone()
    if row is None:
        raise ProblemError(422, "no-product", "There's no such product", which)
    return str(row["id"])


def _member(conn: sqlite3.Connection, email: str) -> str | None:
    row = conn.execute("SELECT id FROM members WHERE email = ?", (email.lower(),)).fetchone()
    return str(row["id"]) if row else None


def give(conn: sqlite3.Connection, where: Place, who: Principal, given: Give) -> dict[str, Any]:
    product_id = _product(conn, given.product)
    member_id, new = find_or_create(conn, str(given.email), given.name, "automation")
    if product_id in access.live_products(conn, member_id) and given.days is None:
        permanent = any(h["permanent"] for h in access.holdings(conn, member_id) if h["product_id"] == product_id)
        if permanent:
            return {"member_id": member_id, "new_member": new, "given": False}
    access.give(conn, member_id, product_id, "manual", access.utc_in(days=given.days) if given.days else None, "", who)
    return {"member_id": member_id, "new_member": new, "given": True}


def end(conn: sqlite3.Connection, where: Place, who: Principal, given: Which) -> dict[str, Any]:
    product_id, member_id = _product(conn, given.product), _member(conn, str(given.email))
    if member_id is None or not access.current_grants(conn, member_id, product_id):
        return {"member_id": member_id or "", "ended": False}
    access.change(conn, member_id, product_id, who, removed=True)
    return {"member_id": member_id, "ended": True}


def check(conn: sqlite3.Connection, where: Place, who: Principal, given: Which) -> dict[str, Any]:
    product_id, member_id = _product(conn, given.product), _member(conn, str(given.email))
    has = member_id is not None and access.can_use(conn, member_id, [product_id])
    return {"member_id": member_id or "", "has_access": has}


ACTIONS: dict[str, tuple[type[BaseModel], Callable[..., dict[str, Any]]]] = {
    "members.give_access": (Give, give),
    "members.end_access": (Which, end),
    "members.check_access": (Which, check),
}


def _declare(
    action: str, name: str, properties: dict[str, Any], required: list[str], returns: list[str]
) -> dict[str, Any]:
    schema = {"type": "object", "required": required, "additionalProperties": False, "properties": properties}
    return {"id": action, "name": name, "input": schema, "returns": returns}


_WHICH: dict[str, Any] = {
    "email": {"type": "string", "format": "email"},
    "product": {"type": "string", "maxLength": 100},
}

MANIFEST_ACTIONS: list[dict[str, Any]] = [
    _declare(
        "members.give_access", "Give someone a product",
        {**_WHICH, "name": {"type": "string", "maxLength": 200}, "days": {"type": ["integer", "null"], "minimum": 1}},
        ["email", "product"], ["member_id", "new_member", "given"],
    ),
    _declare("members.end_access", "End someone's access", _WHICH, ["email", "product"], ["member_id", "ended"]),
    _declare("members.check_access", "Check someone's access", _WHICH, ["email", "product"], ["member_id", "has_access"]),
]  # fmt: skip
