"""/api/v1/deliveries: hand over something made for one member."""

from __future__ import annotations

import mimetypes
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import EmailStr, Field

from .. import deliveries, tenancy
from ..db import transaction
from ..deps import Db, MainDb, OwnerKey, OwnerReadKey, ReadKey, WriteKey, place_of
from ..errors import ProblemError
from ..portal import home_url
from ..schemas import Strict
from .settings import put_group

router = APIRouter(tags=["Deliveries"])


@router.post("/deliveries", status_code=201, summary="Deliver something made for one member")
def deliver(
    request: Request, conn: Db, main: MainDb, _: WriteKey,
    order_id: Annotated[str, Form(min_length=1, max_length=100)],
    email: Annotated[EmailStr, Form()],
    product: Annotated[str, Form(description="The product's id or web address name")],
    title: Annotated[str, Form(min_length=1, max_length=200)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form(max_length=200)] = "",
) -> JSONResponse:  # fmt: skip
    """Puts the file in the member's library and emails them, adding them as a member if they're new.
    Delivering an order that's been delivered changes nothing (200), unless the member has asked for a
    new copy or the old one is gone, when it's replaced."""
    row = conn.execute("SELECT id FROM products WHERE id = ? OR slug = ?", (product, product)).fetchone()
    if row is None:
        raise ProblemError(422, "no-product", "There's no such product", product)
    data = file.file.read(deliveries.MOST + 1)
    if not data or len(data) > deliveries.MOST:
        raise ProblemError(413, "size", "The file must be between 1 byte and 50 MB")
    filename = (file.filename or "report.pdf").replace("/", "_").replace("\\", "_")[:200]
    kind = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    where = place_of(request)
    made = deliveries.deliver(
        conn, where, tenancy.get(main, where.account_id)["name"], home_url(request.app.state.settings, where),
        order=order_id, email=str(email), name=name, product_id=row["id"], title=title, filename=filename, kind=kind, data=data,
    )  # fmt: skip
    return JSONResponse(made, 201 if made["new"] else 200)


@router.get("/deliveries", summary="What's been delivered")
def list_deliveries(conn: Db, _: ReadKey, member: str = "") -> dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM deliveries WHERE ? = '' OR member_id = ? ORDER BY id DESC LIMIT 200", (member, member)
    )
    return {"data": [dict(r) for r in rows]}


class KeepIn(Strict):
    months: Annotated[int, Field(ge=0, le=120)]


@router.get("/settings/deliveries", summary="How long delivered files are kept")
def read_keep(conn: Db, _: OwnerReadKey) -> dict[str, Any]:
    k = deliveries.keep(conn)
    return {"months": k.months, "secret": k.secret}


@router.put("/settings/deliveries", summary="Change how long delivered files are kept")
def put_keep(body: KeepIn, conn: Db, _: OwnerKey) -> dict[str, Any]:
    with transaction(conn):
        k = deliveries.keep(conn).model_copy(update={"months": body.months})
        if not k.secret:
            from ..events import new_secret

            k = k.model_copy(update={"secret": new_secret()})
        put_group(conn, "deliveries", k)
    return {"months": k.months, "secret": k.secret}
