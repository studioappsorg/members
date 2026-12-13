"""/api/v1/settings: the open account's settings (owners change them)."""

from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Any, Literal
from zoneinfo import available_timezones

from fastapi import APIRouter, Request
from pydantic import Field, field_validator

from .. import business, mailer
from ..config import Settings
from ..db import now, transaction
from ..deps import Db, OwnerKey, OwnerReadKey, ReadKey
from ..schemas import Strict

router = APIRouter(prefix="/settings", tags=["Settings"])


class General(Strict):
    timezone: Annotated[str, Field(max_length=60)] = "Australia/Perth"
    currency: Annotated[str, Field(min_length=3, max_length=3)] = "AUD"
    week_starts: Annotated[int, Field(ge=0, le=6)] = 1
    """0 Sunday … 6 Saturday."""
    date_format: Literal["", "dmy", "mdy", "ymd"] = ""
    """How dates are written: 31/12/2026, 12/31/2026 or 2026-12-31. Empty: as each browser does."""

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str) -> str:
        if value not in available_timezones():
            raise ValueError(f"Unknown time zone {value!r}")
        return value

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str) -> str:
        return value.upper()


def get_group(conn: sqlite3.Connection, key: str, model: type[Any]) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    data = json.loads(row["value"]) if row else {}
    try:
        return model(**data)
    except ValueError:
        return model()


def put_group(conn: sqlite3.Connection, key: str, value: Strict) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value.model_dump_json(), now()),
    )


def general(conn: sqlite3.Connection) -> General:
    result: General = get_group(conn, "general", General)
    return result


class RoleNamesIn(Strict):
    user: Annotated[str, Field(max_length=30)] = ""
    """What the everyday role is called here, e.g. Staff. Empty: User (or Member, behind StudioHub)."""

    @field_validator("user")
    @classmethod
    def _not_owner(cls, value: str) -> str:
        if value.lower() == "owner":
            raise ValueError("two roles can't have the same name")
        return value


def role_names(conn: sqlite3.Connection) -> RoleNamesIn:
    result: RoleNamesIn = get_group(conn, "roles", RoleNamesIn)
    return result


def _hub(request: Request) -> bool:
    config: Settings = request.app.state.settings
    return config.hub


@router.get("", summary="The account's settings")
def read_settings(request: Request, conn: Db, _: ReadKey) -> dict[str, Any]:
    """`locked` lists the fields StudioHub looks after, with where in the hub to change each."""
    from .. import shared

    hub = _hub(request)
    return {
        "general": general(conn).model_dump(),
        "role_names": {"owner": "Owner", "user": role_names(conn).user or "User"},
        "locked": shared.locked(conn, hub),
        "business": business.view(conn),
    }


@router.get("/business", summary="What the business sells: its types, product templates and words")
def read_business(conn: Db, _: ReadKey) -> dict[str, Any]:
    return business.view(conn)


@router.put("/business", summary="Change what the business sells")
def put_business(body: business.Business, conn: Db, _: OwnerKey) -> dict[str, Any]:
    with transaction(conn):
        put_group(conn, "business", body)
    return business.view(conn)


@router.put("/general", summary="Change the general settings")
def put_general(body: General, request: Request, conn: Db, _: OwnerKey) -> dict[str, Any]:
    from .. import shared

    before = general(conn).model_dump()
    changed = {k for k, v in body.model_dump().items() if before[k] != v}
    shared.refuse_locked(conn, _hub(request), changed)
    with transaction(conn):
        put_group(conn, "general", body)
    return body.model_dump()


@router.put("/roles", summary="Rename the everyday role")
def put_roles(body: RoleNamesIn, request: Request, conn: Db, _: OwnerKey) -> dict[str, Any]:
    from .. import shared

    shared.refuse_locked(conn, _hub(request), {"role_names"})
    with transaction(conn):
        put_group(conn, "roles", body)
    return body.model_dump()


@router.get("/timezones", summary="Time zone names")
def timezones(_: ReadKey) -> dict[str, Any]:
    return {"data": sorted(z for z in available_timezones() if "/" in z and not z.startswith("Etc/"))}


# ---------------------------------------------------------------------------
# The member area's look and links


Section = Literal["sessions", "courses", "groups", "announcements", "timetable", "library", "account"]
SECTIONS: tuple[Section, ...] = ("sessions", "courses", "groups", "announcements", "timetable", "library", "account")


class Portal(Strict):
    accent: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] = "#4768da"
    logo_url: Annotated[str, Field(max_length=1000, pattern=r"^(https://\S+)?$")] = ""
    support_email: Annotated[str, Field(max_length=200, pattern=r"^(\S+@\S+)?$")] = ""
    help_url: Annotated[str, Field(max_length=1000, pattern=r"^(https?://\S+)?$")] = ""
    terms_url: Annotated[str, Field(max_length=1000, pattern=r"^(https?://\S+)?$")] = ""
    welcome: Annotated[str, Field(max_length=2000)] = ""
    """Markdown under the greeting on the member's dashboard."""
    sections: list[Section] = Field(default_factory=lambda: list(SECTIONS))
    """The dashboard's sections, in order. Ones left out don't show."""


def portal_settings(conn: sqlite3.Connection) -> Portal:
    result: Portal = get_group(conn, "portal", Portal)
    return result


@router.get("/portal", summary="The member area's settings and address")
def read_portal(request: Request, conn: Db, _: ReadKey) -> dict[str, Any]:
    from ..deps import place_of
    from ..portal import home_url

    return {**portal_settings(conn).model_dump(), "url": home_url(request.app.state.settings, place_of(request))}


@router.put("/portal", summary="Change the member area's settings")
def put_portal(body: Portal, conn: Db, _: OwnerKey) -> dict[str, Any]:
    with transaction(conn):
        put_group(conn, "portal", body)
    return body.model_dump()


# ---------------------------------------------------------------------------
# Where the member area is: the hub's address, or a name of the business's own (address.py)


class AddressIn(Strict):
    host: Annotated[str, Field(min_length=4, max_length=253)]


def _address_view(request: Request, conn: sqlite3.Connection, saved: dict[str, Any]) -> dict[str, Any]:
    from ..deps import place_of
    from ..portal import home_url

    settings: Settings = request.app.state.settings
    where = place_of(request)
    return {
        **saved,
        "url": home_url(settings, where),
        "hub_url": home_url(settings, where, own=False),
        "can_choose": settings.hub,
    }


def _hub_account(request: Request) -> str:
    from ..deps import place_of
    from ..tenancy import hub_name

    return hub_name(request.app.state.settings, place_of(request).account_id)


@router.get("/address", summary="Where the member area is: the hub's address or a name of its own")
def read_address(request: Request, conn: Db, _: ReadKey) -> dict[str, Any]:
    from .. import address

    return _address_view(request, conn, address.read(conn))


@router.put("/address", summary="Put the member area on a name of the business's own")
def put_address(body: AddressIn, request: Request, conn: Db, _: OwnerKey) -> dict[str, Any]:
    """StudioHub checks the DNS, then serves the name and gets its certificate (status `waiting`,
    `certificate`, then `live`). Until it's live, links keep using the hub's address."""
    from .. import address

    saved = address.choose(request.app.state.settings, conn, _hub_account(request), body.host)
    return _address_view(request, conn, saved)


@router.post("/address/check", summary="Ask StudioHub to check the name again now")
def check_address(request: Request, conn: Db, _: OwnerKey) -> dict[str, Any]:
    from .. import address

    return _address_view(request, conn, address.check(request.app.state.settings, conn, _hub_account(request)))


@router.delete("/address", summary="Put the member area back on the hub's address")
def delete_address(request: Request, conn: Db, _: OwnerKey) -> dict[str, Any]:
    from .. import address

    return _address_view(request, conn, address.drop(request.app.state.settings, conn, _hub_account(request)))


# ---------------------------------------------------------------------------
# Email sending (SMTP)


class SmtpIn(Strict):
    host: Annotated[str, Field(max_length=200)] = ""
    port: Annotated[int, Field(ge=1, le=65535)] = 587
    username: Annotated[str, Field(max_length=200)] = ""
    password: Annotated[str, Field(max_length=500)] | None = None
    """Leave out to keep the current password."""
    security: Literal["starttls", "tls", "none"] = "starttls"
    from_name: Annotated[str, Field(max_length=200)] = ""
    from_email: Annotated[str, Field(max_length=200)] = ""


class TestSend(Strict):
    to: Annotated[str, Field(min_length=3, max_length=200)]


@router.get("/smtp", summary="Email sending settings (no password)")
def read_smtp(request: Request, conn: Db, _: OwnerReadKey) -> dict[str, Any]:
    from .. import shared

    return mailer.smtp_settings(conn).public() | {"hub": shared.sending_view(request.app.state.settings, conn)}


@router.put("/smtp", summary="Change email sending settings")
def put_smtp(body: SmtpIn, conn: Db, _: OwnerKey) -> dict[str, Any]:
    current = mailer.smtp_settings(conn)
    data = body.model_dump()
    if body.password is None:
        data["password"] = current.password
    updated = mailer.Smtp(**data)
    with transaction(conn):
        put_group(conn, "smtp", updated)
    return updated.public()


@router.post("/smtp/test", summary="Send a test email")
def test_smtp(body: TestSend, request: Request, conn: Db, _: OwnerKey) -> dict[str, Any]:
    config = mailer.smtp_settings(conn)
    message = mailer.Message(
        to=body.to,
        subject="Members test email",
        text="This is a test from Members. Your email settings work.",
    )
    try:
        mailer.send(config, [mailer.build(message, config)])
    except mailer.SendError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": f"Sent to {body.to}."}
