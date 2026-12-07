"""/api/v1/announcements and /certificates: what members see on their dashboard, and what they earn."""

from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from pydantic import Field

from .. import access, audit, certificate
from ..db import now, transaction
from ..deps import Db, OwnerKey, ReadKey, WriteKey, place_of
from ..ids import new_id
from ..schemas import Long, Strict
from .content import Title, one
from .products import get_product
from .settings import put_group

router = APIRouter(tags=["Dashboard"])
Day = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")]


class AnnouncementIn(Strict):
    title: Title
    body: Long = ""
    products: list[str] = []
    """For people with any of these. Empty: everyone."""
    starts_on: Day | None = None
    ends_on: Day | None = None


def view(r: sqlite3.Row) -> dict[str, Any]:
    return {
        **dict(r),
        "products": json.loads(r["products"]),
        "showing": r["starts_at"] <= now() and (not r["ends_at"] or r["ends_at"] > now()),
    }


@router.get("/announcements", summary="Announcements")
def list_announcements(conn: Db, _: ReadKey) -> dict[str, Any]:
    return {"data": [view(r) for r in conn.execute("SELECT * FROM announcements ORDER BY starts_at DESC")]}


def _times(conn: sqlite3.Connection, body: AnnouncementIn) -> tuple[str, str | None]:
    from datetime import date, datetime, time

    from .. import clock

    starts = now()
    if body.starts_on:
        starts = access.iso(datetime.combine(date.fromisoformat(body.starts_on), time(0), tzinfo=clock.zone(conn)))
    return starts, access.end_of_day(conn, body.ends_on) if body.ends_on else None


@router.post("/announcements", status_code=201, summary="Announce something")
def add(body: AnnouncementIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        for p in body.products:
            get_product(conn, p)
        id_ = new_id("announcement")
        starts, ends = _times(conn, body)
        conn.execute(
            "INSERT INTO announcements VALUES (?, ?, ?, ?, ?, ?, ?)",
            (id_, body.title, body.body, json.dumps(body.products), starts, ends, now()),
        )
        audit.record(conn, who, "announcement", id_, "created", {"title": body.title})
    return view(one(conn, "announcements", "Announcement", id_))


@router.put("/announcements/{announcement_id}", summary="Change an announcement")
def put(announcement_id: str, body: AnnouncementIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        row = one(conn, "announcements", "Announcement", announcement_id)
        starts, ends = _times(conn, body)
        conn.execute(
            "UPDATE announcements SET title = ?, body = ?, products = ?, starts_at = ?, ends_at = ? WHERE id = ?",
            (
                body.title,
                body.body,
                json.dumps(body.products),
                starts if body.starts_on else row["starts_at"],
                ends,
                announcement_id,
            ),
        )
    return view(one(conn, "announcements", "Announcement", announcement_id))


@router.delete("/announcements/{announcement_id}", status_code=204, summary="Delete an announcement")
def delete(announcement_id: str, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        one(conn, "announcements", "Announcement", announcement_id)
        conn.execute("DELETE FROM announcements WHERE id = ?", (announcement_id,))
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Certificates


class CertPatch(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    revoked: bool | None = None
    reason: Annotated[str, Field(max_length=300)] = ""


@router.get("/certificates", summary="Certificates")
def list_certificates(conn: Db, _: ReadKey, member: str = "") -> dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM certificates WHERE ? = '' OR member_id = ? ORDER BY issued_at DESC LIMIT 500", (member, member)
    )
    return {"data": [dict(r) for r in rows]}


@router.patch("/certificates/{certificate_id}", summary="Correct, revoke or restore a certificate")
def patch_certificate(certificate_id: str, body: CertPatch, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        row = one(conn, "certificates", "Certificate", certificate_id)
        if body.name:
            conn.execute("UPDATE certificates SET name = ? WHERE id = ?", (body.name, certificate_id))
        if body.revoked is not None:
            conn.execute(
                "UPDATE certificates SET revoked_at = ?, reason = ? WHERE id = ?",
                (now() if body.revoked else None, body.reason if body.revoked else "", certificate_id),
            )
        changed = body.model_dump(exclude_defaults=True) | {"certificate": certificate_id}
        audit.record(conn, who, "member", row["member_id"], "certificate changed", changed)
    return dict(one(conn, "certificates", "Certificate", certificate_id))


@router.get("/settings/certificate", summary="What certificates look like")
def read_template(conn: Db, _: ReadKey) -> dict[str, Any]:
    return certificate.template(conn).model_dump()


@router.put("/settings/certificate", summary="Change what certificates look like")
def put_template(body: certificate.Template, conn: Db, _: OwnerKey) -> dict[str, Any]:
    for f in (body.signature_file, body.logo_file):
        if f:
            one(conn, "files", "File", f)
    with transaction(conn):
        put_group(conn, "certificate", body)
    return body.model_dump()


@router.get("/settings/certificate/sample", summary="A sample certificate", response_class=Response)
def sample(request: Request, conn: Db, _: ReadKey) -> Response:
    from ..portal import home_url

    where = place_of(request)
    example = {
        "id": "SAMPL-00000-00000",
        "name": "Alex Example",
        "course": "Your Course",
        "extra": "",
        "issued_at": now(),
    }
    data = certificate.pdf(
        conn, where, example, "Your business", f"{home_url(request.app.state.settings, where)}/verify/sample"
    )
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": "inline; filename=sample.pdf"})
