"""/api/v1/members/import: bring members in from a spreadsheet (a CSV), such as another system's."""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass, field
from typing import Annotated, Any

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse

from .. import access, audit, portal, tenancy
from ..db import transaction
from ..deps import Db, MainDb, ReadKey, WriteKey, place_of
from ..errors import ProblemError
from .members import find_or_create

router = APIRouter(prefix="/members", tags=["Members"])
MOST = 10 << 20

# What other systems call these columns.
NAMES = {
    "email": ("email", "email address", "e-mail", "member email", "user email"),
    "name": ("name", "full name", "member name"),
    "first": ("first name", "firstname", "first_name"),
    "last": ("last name", "lastname", "last_name", "surname"),
    "product": ("product", "products", "offer", "course", "courses", "offer title", "product title", "membership"),
    "ends_on": ("ends_on", "ends on", "ends", "expires", "expiry", "expiry date", "access until"),
}


@dataclass
class Found:
    rows: list[tuple[int, str, str, str | None, str | None]] = field(default_factory=list)
    """(line, email, name, product id, end)"""
    problems: list[dict[str, Any]] = field(default_factory=list)
    products: dict[str, int] = field(default_factory=dict)


def _read(conn: sqlite3.Connection, upload: UploadFile) -> Found:
    raw = upload.file.read(MOST + 1)
    if len(raw) > MOST:
        raise ProblemError(413, "too-big", "That file is over 10 MB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    reader = csv.reader(io.StringIO(text))
    try:
        head = [h.strip().lower() for h in next(reader)]
    except (StopIteration, csv.Error):
        raise ProblemError(422, "empty", "There's nothing in that file") from None
    at = {key: next((head.index(n) for n in names if n in head), None) for key, names in NAMES.items()}
    if at["email"] is None:
        raise ProblemError(
            422, "no-email", "There's no email column", "The first row must name the columns, with one called email."
        )
    known: dict[str, sqlite3.Row] = {}
    for p in conn.execute("SELECT * FROM products"):
        known |= {p["name"].strip().lower(): p, p["slug"]: p, p["id"].lower(): p}
    out = Found()

    def cell(row: list[str], key: str) -> str:
        n = at[key]
        return row[n].strip() if n is not None and n < len(row) else ""

    try:
        for row in reader:
            if not any(c.strip() for c in row):
                continue
            line = reader.line_num

            def bad(why: str, line: int = line) -> None:
                out.problems.append({"line": line, "problem": why})

            email = cell(row, "email").lower()
            try:
                validate_email(email, check_deliverability=False)
            except EmailNotValidError:
                bad(f"“{email}” isn't an email address" if email else "There's no email address")
                continue
            name = cell(row, "name") or f"{cell(row, 'first')} {cell(row, 'last')}".strip()
            ends = None
            if cell(row, "ends_on"):
                try:
                    ends = access.end_of_day(conn, cell(row, "ends_on"))
                except ProblemError:
                    bad(f"“{cell(row, 'ends_on')}” isn't a date like 2026-12-31")
                    continue
            wanted = [w.strip() for w in cell(row, "product").split(";") if w.strip()]
            if not wanted:
                out.rows.append((line, email, name, None, None))
            for w in wanted:
                product = known.get(w.lower())
                if product is None:
                    bad(f"There's no product called “{w}”")
                    continue
                out.rows.append((line, email, name, product["id"], ends))
                out.products[product["name"]] = out.products.get(product["name"], 0) + 1
    except csv.Error as exc:
        raise ProblemError(422, "bad-csv", "That file couldn't be read", f"Line {reader.line_num}: {exc}") from exc
    return out


def _summary(found: Found) -> dict[str, Any]:
    return {
        "members": len({r[1] for r in found.rows}), "products": found.products, "problems": found.problems[:200],
        "problem_count": len(found.problems),
    }  # fmt: skip


@router.get("/import-template", summary="A CSV to fill in", response_class=PlainTextResponse)
def template(_: ReadKey) -> PlainTextResponse:
    return PlainTextResponse(
        "email,name,product,ends_on\r\nsam@example.com,Sam Lee,The Handbook,\r\npat@example.com,Pat Jones,The Circle,2027-06-30\r\n",
        media_type="text/csv", headers={"Content-Disposition": "attachment; filename=members.csv"},
    )  # fmt: skip


@router.post("/import/preview", summary="Check a CSV without importing it")
def preview(conn: Db, _: WriteKey, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    return _summary(_read(conn, file))


@router.post("/import", summary="Import members from a CSV")
def import_members(
    request: Request, conn: Db, main: MainDb, who: WriteKey,
    file: Annotated[UploadFile, File()], welcome: Annotated[bool, Form()] = False,
) -> dict[str, Any]:  # fmt: skip
    """Nobody's emailed unless `welcome` is set. Rows with problems are left out. Importing the same
    file twice changes nothing the second time."""
    found = _read(conn, file)
    added = given = 0
    where = place_of(request)
    business, url = tenancy.get(main, where.account_id)["name"], portal.home_url(request.app.state.settings, where)
    with transaction(conn):
        greeted: set[str] = set()
        for _line, email, name, product_id, ends in found.rows:
            member_id, new = find_or_create(conn, email, name, "import")
            added += new
            if (
                product_id
                and not conn.execute(
                    "SELECT 1 FROM grants WHERE member_id = ? AND product_id = ? AND source = 'import' AND ends_at IS ?",
                    (member_id, product_id, ends),
                ).fetchone()
            ):
                access.give(conn, member_id, product_id, "import", ends, "", who)
                given += 1
            if welcome and new and member_id not in greeted:
                greeted.add(member_id)
                member = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
                portal.send_link(
                    conn, member, business, url, "Everything you have with us is now in your own library.", f"Your library at {business}"
                )  # fmt: skip
        audit.record(conn, who, "members", "import", "imported", {"members": added, "access": given})
    return {**_summary(found), "added": added, "given": given}
