"""/api/v1/members: customers, and what each of them has access to."""

from __future__ import annotations

import secrets
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response
from pydantic import EmailStr, Field

from .. import access, audit, credits
from ..accounts import token_hash
from ..db import now, transaction
from ..deps import Db, MainDb, Paging, ReadKey, WriteKey, place_of
from ..errors import ProblemError, not_found
from ..ids import new_id
from ..schemas import Medium, Strict
from .products import get_product

router = APIRouter(prefix="/members", tags=["Members"])


class MemberIn(Strict):
    email: EmailStr
    name: Annotated[str, Field(max_length=200)] = ""
    notes: Medium = ""


class MemberPatch(Strict):
    email: EmailStr | None = None
    name: Annotated[str, Field(max_length=200)] | None = None
    notes: Medium | None = None


class GiveIn(Strict):
    product_id: str
    ends_on: str | None = None
    """The last day, like 2026-12-31. Leave out for good."""
    note: Annotated[str, Field(max_length=500)] = ""


class ChangeIn(Strict):
    enabled: bool | None = None
    ends_on: str | None = None
    permanent: bool = False
    remove: bool = False
    with_included: bool = False
    """Do the same to what came with it."""
    cancel_billing: bool = False
    """Also stop Stripe charging for it."""
    note: Annotated[str, Field(max_length=500)] = ""


class BulkIn(Strict):
    member_ids: Annotated[list[str], Field(min_length=1, max_length=1000)]
    product_id: str
    action: Annotated[str, Field(pattern="^(give|disable|enable)$")]
    ends_on: str | None = None
    note: Annotated[str, Field(max_length=500)] = ""


def get_member(conn: sqlite3.Connection, member_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM members WHERE id = ? AND deleted_at IS NULL", (member_id,)
    ).fetchone()
    if row is None:
        raise not_found("Member", member_id)
    return row


def find_or_create(conn: sqlite3.Connection, email: str, name: str = "", source: str = "manual") -> tuple[str, bool]:
    """Call inside a transaction. (the member's id, whether they're new)."""
    email = email.strip().lower()
    row = conn.execute("SELECT id, name FROM members WHERE email = ?", (email,)).fetchone()
    if row is not None:
        if name and not row["name"]:
            conn.execute("UPDATE members SET name = ? WHERE id = ?", (name[:200], row["id"]))
        return str(row["id"]), False
    member_id = new_id("member")
    conn.execute(
        "INSERT INTO members (id, email, name, source, created_at) VALUES (?, ?, ?, ?, ?)",
        (member_id, email, name.strip()[:200], source, now()),
    )
    return member_id, True


_PUBLIC = ("id", "email", "name", "timezone", "source", "notes", "created_at", "last_seen_at")


def view(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in _PUBLIC}


def detail(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    return {
        **view(row),
        "access": access.holdings(conn, row["id"]),
        "credits": credits.balance(conn, row["id"]),
        "history": access.history(conn, row["id"]),
        "audit": audit.history(conn, "member", row["id"], 50),
    }


@router.get("", summary="Members")
def list_members(
    conn: Db,
    _: ReadKey,
    page: Paging,
    q: str = "",
    product: str = "",
    offset: Annotated[int | None, Query(ge=0, description="Skip this many, in place of a cursor; adds `total`")] = None,
) -> dict[str, Any]:
    where = ["m.deleted_at IS NULL"]
    params: dict[str, Any] = {"now": now(), "after": page.after or "", "limit": page.limit + 1, "offset": offset or 0}
    if q.strip():
        where.append("(m.email LIKE :q ESCAPE '\\' OR m.name LIKE :q ESCAPE '\\')")
        safe = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params["q"] = f"%{safe}%"
    if product:
        where.append(
            f"EXISTS (SELECT 1 FROM grants g WHERE g.member_id = m.id AND g.product_id = :p AND {access.LIVE})"
        )
        params["p"] = product
    if page.after and offset is None:
        where.append("m.id < :after")  # newest first
    rows = conn.execute(
        f"SELECT m.* FROM members m WHERE {' AND '.join(where)} ORDER BY m.id DESC LIMIT :limit OFFSET :offset", params
    ).fetchall()
    data = []
    for r in rows:
        names = [h["name"] for h in access.holdings(conn, r["id"]) if h["state"] == "active"]
        data.append({**view(r), "products": names})
    if offset is None:
        return page.result(data)
    total = conn.execute(f"SELECT COUNT(*) FROM members m WHERE {' AND '.join(where)}", params).fetchone()[0]
    return {**page.result(data), "total": total}


@router.post("", status_code=201, summary="Add a member")
def add_member(body: MemberIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        member_id, new = find_or_create(conn, body.email, body.name)
        if not new:
            raise ProblemError(409, "member-exists", "There's already a member with that email")
        conn.execute("UPDATE members SET notes = ? WHERE id = ?", (body.notes, member_id))
        audit.record(conn, who, "member", member_id, "created")
    return detail(conn, get_member(conn, member_id))


@router.post("/bulk-access", summary="Give or switch off a product for several members")
def bulk(body: BulkIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    done = 0
    with transaction(conn):
        get_product(conn, body.product_id)
        ends = access.end_of_day(conn, body.ends_on) if body.ends_on else None
        for member_id in dict.fromkeys(body.member_ids):
            get_member(conn, member_id)
            if body.action == "give":
                access.give(conn, member_id, body.product_id, "manual", ends, body.note, who)
                done += 1
            elif access.current_grants(conn, member_id, body.product_id):
                access.change(conn, member_id, body.product_id, who, enabled=body.action == "enable", note=body.note)
                done += 1
        audit.record(conn, who, "product", body.product_id, f"{body.action} for {done} members", {"note": body.note})
    return {"done": done}


@router.get("/{member_id}", summary="One member, with their access and history")
def read_member(member_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return detail(conn, get_member(conn, member_id))


@router.patch("/{member_id}", summary="Change a member's details")
def patch_member(member_id: str, body: MemberPatch, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        before = dict(get_member(conn, member_id))
        changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
        if "email" in changes:
            changes["email"] = changes["email"].lower()
            taken = conn.execute(
                "SELECT 1 FROM members WHERE email = ? AND id != ?", (changes["email"], member_id)
            ).fetchone()
            if taken:
                raise ProblemError(409, "member-exists", "Another member has that email")
            if changes["email"] != before["email"]:  # whoever had the old address is signed out
                for table in ("member_sessions", "member_codes", "member_links"):
                    conn.execute(f"DELETE FROM {table} WHERE member_id = ?", (member_id,))
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            conn.execute(f"UPDATE members SET {sets} WHERE id = :id", {**changes, "id": member_id})
            audit.record(conn, who, "member", member_id, "updated", audit.diff(before, changes))
    return detail(conn, get_member(conn, member_id))


@router.post("/{member_id}/access", summary="Give access to a product")
def give(member_id: str, body: GiveIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        row = get_member(conn, member_id)
        get_product(conn, body.product_id)
        ends = access.end_of_day(conn, body.ends_on) if body.ends_on else None
        access.give(conn, member_id, body.product_id, "manual", ends, body.note, who)
        audit.record(conn, who, "member", member_id, "access given", {"product": body.product_id, "note": body.note})
    return detail(conn, row)


@router.patch("/{member_id}/access/{product_id}", summary="Change, switch off or remove access")
def change(member_id: str, product_id: str, body: ChangeIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    from .. import billing

    with transaction(conn):
        row = get_member(conn, member_id)
        ends = access.end_of_day(conn, body.ends_on) if body.ends_on else None
        access.change(
            conn, member_id, product_id, who, body.enabled, ends, body.permanent, body.remove, body.note,
            body.with_included,
        )  # fmt: skip
        if body.cancel_billing:
            billing.stop_charging(conn, member_id, product_id)
        changed = body.model_dump(exclude_defaults=True) | {"product": product_id}
        audit.record(conn, who, "member", member_id, "access changed", changed)
    if body.cancel_billing:
        billing.cancel_due(conn)
    return detail(conn, row)


class CreditsIn(Strict):
    kind: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,29}$")] = "class"
    change: Annotated[int, Field(ge=-1000, le=1000)]
    """More than 0 gives that many (a new batch); less than 0 takes from what they have."""
    note: Annotated[str, Field(min_length=1, max_length=300)]
    """Why. Members see it in their history."""
    until: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    """Given credits last until the end of this day. None: they don't run out."""


class RestoreIn(Strict):
    ref: Annotated[str, Field(min_length=1, max_length=200)]
    note: Annotated[str, Field(min_length=1, max_length=300)]


@router.get("/{member_id}/credits", summary="A member's credits: what they have, and every change")
def read_credits(member_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    get_member(conn, member_id)
    return {"balance": credits.balance(conn, member_id), "history": credits.history(conn, member_id)}


@router.post("/{member_id}/credits", summary="Give or take credits by hand")
def adjust_credits(member_id: str, body: CreditsIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    if body.change == 0:
        raise ProblemError(422, "no-change", "Give or take at least one")
    with transaction(conn):
        get_member(conn, member_id)
        until = access.end_of_day(conn, body.until) if body.until else None
        credits.adjust(conn, member_id, body.kind, body.change, body.note, who, until)
        audit.record(
            conn, who, "member", member_id, "credits", {"kind": body.kind, "change": body.change, "note": body.note}
        )
    return {"balance": credits.balance(conn, member_id), "history": credits.history(conn, member_id)}


@router.post("/{member_id}/credits/restore", summary="Give back credits a booking used")
def restore_credits(member_id: str, body: RestoreIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        get_member(conn, member_id)
        if not conn.execute(
            "SELECT 1 FROM credit_moves WHERE ref = ? AND member_id = ?", (body.ref, member_id)
        ).fetchone():
            raise not_found("Booking", body.ref)
        if not credits.restore(conn, body.ref, body.note, who):
            raise ProblemError(409, "nothing-used", "That booking hasn't used any credits")
        audit.record(conn, who, "member", member_id, "credits restored", {"ref": body.ref, "note": body.note})
    return {"balance": credits.balance(conn, member_id), "history": credits.history(conn, member_id)}


@router.post("/{member_id}/view-as", summary="A link to see the member area as they do")
def view_as(member_id: str, request: Request, conn: Db, who: WriteKey) -> dict[str, Any]:
    """Read-only, for an hour. The link works once, within two minutes, and its use is logged."""
    token = secrets.token_urlsafe(32)
    with transaction(conn):
        get_member(conn, member_id)
        conn.execute(
            "INSERT INTO member_links (token_hash, member_id, kind, by_name, expires_at) VALUES (?, ?, 'view', ?, ?)",
            (token_hash(token), member_id, who.name, access.utc_in(minutes=2)),
        )
        audit.record(conn, who, "member", member_id, "viewed as member")
    from ..portal import home_url

    return {"url": f"{home_url(request.app.state.settings, place_of(request))}/view/{token}"}


@router.post("/{member_id}/send-link", status_code=202, summary="Email a member a sign-in link")
def send_link(member_id: str, request: Request, conn: Db, main: MainDb, who: WriteKey) -> dict[str, Any]:
    from .. import portal, tenancy

    where = place_of(request)
    business = tenancy.get(main, where.account_id)["name"]
    with transaction(conn):
        row = get_member(conn, member_id)
        url = portal.home_url(request.app.state.settings, where)
        portal.send_link(conn, row, business, url, "Here's your way in.", f"Your sign-in link for {business}")
        audit.record(conn, who, "member", member_id, "sign-in link sent")
    return {"sent_to": row["email"]}


@router.get("/{member_id}/export", summary="Everything kept about a member")
def export(member_id: str, conn: Db, who: ReadKey) -> dict[str, Any]:
    from .. import privacy

    get_member(conn, member_id)
    return privacy.export(conn, member_id)


@router.delete("/{member_id}", status_code=204, summary="Delete a member (their payments stay, without their details)")
def delete(member_id: str, request: Request, conn: Db, who: WriteKey) -> Response:
    from .. import billing, privacy

    get_member(conn, member_id)
    privacy.erase(conn, place_of(request), member_id)
    with transaction(conn):
        audit.record(conn, who, "member", member_id, "deleted")
    billing.cancel_due(conn)
    return Response(status_code=204)
