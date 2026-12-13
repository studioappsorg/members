"""/api/v1/products: what can be bought or given, and its prices."""

from __future__ import annotations

import re
import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Response
from pydantic import Field, model_validator

from .. import audit
from ..db import now, transaction
from ..deps import Db, ReadKey, WriteKey
from ..errors import ProblemError, not_found
from ..ids import new_id
from ..schemas import Long, Medium, Strict

router = APIRouter(tags=["Products"])

Kind = Literal["membership", "digital", "bundle"]
KIND = r"^[a-z][a-z0-9-]{0,29}$"
"""A credit kind: class, workshop, session…"""
Name = Annotated[str, Field(min_length=1, max_length=200)]
WebAddress = Annotated[str, Field(max_length=1000, pattern=r"^(https?://\S+)?$")]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "product"


class ProductIn(Strict):
    name: Name
    type: Kind | None = None
    """None: the template's type, or digital."""
    template: Annotated[str, Field(max_length=40)] = ""
    """Which product template it was made from (Settings > Business lists them)."""
    credits: Annotated[int, Field(ge=0, le=1000)] | None = None
    """Credits each purchase (or each paid period of a membership) gives. None: the template's."""
    credits_unlimited: bool | None = None
    credit_kind: Annotated[str, Field(pattern=KIND)] = "class"
    slug: Annotated[str, Field(max_length=80, pattern=r"^[a-z0-9]*(-[a-z0-9]+)*$")] = ""
    summary: Medium = ""
    description: Long = ""
    image_url: WebAddress = ""
    status: Literal["draft", "live", "archived"] = "draft"


class ProductPatch(Strict):
    name: Name | None = None
    type: Kind | None = None
    slug: Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")] | None = None
    summary: Medium | None = None
    description: Long | None = None
    image_url: WebAddress | None = None
    status: Literal["draft", "live", "archived"] | None = None
    maker_url: Annotated[str, Field(max_length=1000, pattern=r"^(https?://\S+)?$")] | None = None
    """Made to order: asked to make one each time it's bought."""
    max_downloads: Annotated[int, Field(ge=0, le=1000)] | None = None
    """How many times each file may be downloaded. 0: no limit."""
    download_days: Annotated[int, Field(ge=0, le=3650)] | None = None
    """For how long after getting it. 0: no limit."""
    credits: Annotated[int, Field(ge=0, le=1000)] | None = None
    """Credits each purchase (or each paid period) gives. 0: none. Purchases already made keep theirs."""
    credits_unlimited: bool | None = None
    credit_kind: Annotated[str, Field(pattern=KIND)] | None = None


class PriceIn(Strict):
    kind: Literal["free", "one_off", "recurring", "plan"]
    label: Annotated[str, Field(max_length=100)] = ""
    amount: Annotated[int, Field(ge=0, le=100_000_000)] = 0
    """In cents. For a payment plan, each payment."""
    currency: Annotated[str, Field(pattern=r"^[A-Za-z]{3}$")] = "AUD"
    access_days: Annotated[int, Field(ge=1, le=36500)] | None = None
    interval: Literal["month", "year"] | None = None
    trial_days: Annotated[int, Field(ge=0, le=730)] = 0
    payments: Annotated[int, Field(ge=2, le=36)] | None = None
    active: bool = True

    @model_validator(mode="after")
    def _sensible(self) -> PriceIn:
        self.currency = self.currency.upper()
        if self.kind == "free":
            self.amount = 0
        elif self.amount < 50:
            raise ValueError("The price must be at least 0.50 (or make it free)")
        if self.kind == "recurring" and not self.interval:
            raise ValueError("Say whether it's paid each month or each year")
        if self.kind == "plan":
            self.interval = self.interval or "month"
            if not self.payments:
                raise ValueError("Say how many payments the plan has")
            self.trial_days = 0
        if self.kind in ("free", "one_off"):
            self.interval, self.payments, self.trial_days = None, None, 0
        else:
            self.access_days = None
        if self.kind == "recurring":
            self.payments = None
        return self


def get_product(conn: sqlite3.Connection, product_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise not_found("Product", product_id)
    return row


def price_view(r: sqlite3.Row) -> dict[str, Any]:
    return {**dict(r), "active": bool(r["active"])}


def view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    prices = conn.execute("SELECT * FROM prices WHERE product_id = ? ORDER BY position, id", (row["id"],))
    return {**dict(row), "credits_unlimited": bool(row["credits_unlimited"]), "prices": [price_view(p) for p in prices]}


def _free_slug(conn: sqlite3.Connection, wanted: str, own: str = "") -> str:
    slug, n = wanted, 2
    while conn.execute("SELECT 1 FROM products WHERE slug = ? AND id != ?", (slug, own)).fetchone():
        slug, n = f"{wanted}-{n}", n + 1
    return slug


@router.get("/products", summary="Products")
def list_products(conn: Db, _: ReadKey, archived: bool = False) -> dict[str, Any]:
    from .. import access

    live = {
        r[0]: r[1]
        for r in conn.execute(
            f"SELECT g.product_id, COUNT(DISTINCT g.member_id) FROM grants g WHERE {access.LIVE} GROUP BY g.product_id",
            {"now": now()},
        )
    }
    rows = conn.execute(
        "SELECT * FROM products" + ("" if archived else " WHERE status != 'archived'") + " ORDER BY name"
    ).fetchall()
    return {"data": [{**view(conn, r), "members": live.get(r["id"], 0)} for r in rows]}


@router.post("/products", status_code=201, summary="Add a product")
def add_product(body: ProductIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    from .. import business

    template = body.template if body.template != "other" else ""
    if template and template not in business.TEMPLATE_KEYS:
        raise ProblemError(422, "unknown-template", "There's no product template by that name")
    shape = next((t for t in business.TEMPLATES if t["key"] == template), {})
    kind = body.type or shape.get("type", "digital")
    given = shape.get("credits")
    count = body.credits if body.credits is not None else given if isinstance(given, int) else None
    unlimited = body.credits_unlimited if body.credits_unlimited is not None else given == "unlimited"
    with transaction(conn):
        product_id = new_id("product")
        data = {**body.model_dump(), "type": kind, "template": template, "credits": count or None,
                "credits_unlimited": int(unlimited)}  # fmt: skip
        data["slug"] = _free_slug(conn, data["slug"] or slugify(body.name))
        conn.execute(
            "INSERT INTO products (id, name, slug, type, template, summary, description, image_url, status, credits,"
            " credits_unlimited, credit_kind, created_at, updated_at) VALUES (:id, :name, :slug, :type, :template,"
            " :summary, :description, :image_url, :status, :credits, :credits_unlimited, :credit_kind, :at, :at)",
            {**data, "id": product_id, "at": now()},
        )
        audit.record(conn, who, "product", product_id, "created", {"name": body.name})
    return view(conn, get_product(conn, product_id))


@router.get("/products/{product_id}", summary="One product")
def read_product(product_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return view(conn, get_product(conn, product_id))


@router.patch("/products/{product_id}", summary="Change a product")
def patch_product(product_id: str, body: ProductPatch, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        before = dict(get_product(conn, product_id))
        changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
        for limit in ("max_downloads", "download_days", "credits"):
            if limit in changes:
                changes[limit] = changes[limit] or None
        if body.credits == 0:
            changes["credits"] = None
        if "credits_unlimited" in changes:
            changes["credits_unlimited"] = int(changes["credits_unlimited"])
        if "slug" in changes and _free_slug(conn, changes["slug"], product_id) != changes["slug"]:
            raise ProblemError(409, "slug-taken", "Another product has that web address")
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            conn.execute(
                f"UPDATE products SET {sets}, updated_at = :at WHERE id = :id",
                {**changes, "at": now(), "id": product_id},
            )
            audit.record(conn, who, "product", product_id, "updated", audit.diff(before, changes))
    return view(conn, get_product(conn, product_id))


@router.post("/products/{product_id}/prices", status_code=201, summary="Add a price")
def add_price(product_id: str, body: PriceIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        get_product(conn, product_id)
        price_id = new_id("price")
        conn.execute(
            "INSERT INTO prices (id, product_id, kind, label, amount, currency, access_days, interval, trial_days,"
            " payments, active, created_at) VALUES (:id, :product, :kind, :label, :amount, :currency, :access_days,"
            " :interval, :trial_days, :payments, :active, :at)",
            {**body.model_dump(), "id": price_id, "product": product_id, "at": now()},
        )
        audit.record(conn, who, "product", product_id, "price added", body.model_dump())
    return price_view(conn.execute("SELECT * FROM prices WHERE id = ?", (price_id,)).fetchone())


@router.delete("/prices/{price_id}", status_code=204, summary="Stop selling at a price")
def stop_price(price_id: str, conn: Db, who: WriteKey) -> Response:
    """The price is kept (orders refer to it) but can't be bought at any more."""
    with transaction(conn):
        row = conn.execute("SELECT * FROM prices WHERE id = ?", (price_id,)).fetchone()
        if row is None:
            raise not_found("Price", price_id)
        conn.execute("UPDATE prices SET active = 0 WHERE id = ?", (price_id,))
        audit.record(conn, who, "product", row["product_id"], "price stopped", {"price": price_id})
    return Response(status_code=204)
