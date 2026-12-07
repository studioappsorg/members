"""/api/v1/accounts: the accounts you can open, switching between them, and (for the
install's administrator) every account on the install."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Cookie, Request
from pydantic import Field

from .. import accounts as logins
from .. import tenancy
from ..config import Settings
from ..db import transaction
from ..deps import AdminPrincipal, Db, MainDb, OwnerKey, ReadKey, UserPrincipal
from ..errors import ProblemError
from ..schemas import Strict
from .auth import me_for

router = APIRouter(prefix="/accounts", tags=["Accounts"])
SessionCookie = Annotated[str | None, Cookie(alias=logins.SESSION_COOKIE)]


class AccountCreate(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    open: bool = True


class AccountRename(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]


class AccountStatus(Strict):
    status: Literal["active", "suspended"]


@router.get("", summary="The accounts you belong to")
def mine(main: MainDb, person: UserPrincipal) -> dict[str, Any]:
    return {"data": tenancy.for_user(main, person.id)}


@router.get("/current", summary="The open account")
def current(main: MainDb, who: ReadKey) -> dict[str, Any]:
    assert who.account_id is not None
    row = tenancy.get(main, who.account_id)
    return {
        "id": row["id"],
        "name": row["name"],
        "status": row["status"],
        "created_at": row["created_at"],
        "role": who.role,
        "logins": len(tenancy.members(main, who.account_id)),
    }


@router.patch("/current", summary="Rename the open account (owners)")
def rename(body: AccountRename, request: Request, main: MainDb, conn: Db, who: OwnerKey) -> dict[str, Any]:
    from .. import shared

    assert who.account_id is not None
    settings: Settings = request.app.state.settings
    shared.refuse_locked(conn, settings.hub, {"account_name"})
    with transaction(main):
        main.execute("UPDATE accounts SET name = ? WHERE id = ?", (body.name, who.account_id))
    return current(main, who)


@router.post("/{account_id}/open", summary="Switch to another account")
def open_account(
    account_id: str, main: MainDb, person: UserPrincipal, mb_session: SessionCookie = None
) -> dict[str, Any]:
    if not mb_session:
        raise ProblemError(401, "unauthorized", "Please log in", None)
    row = tenancy.get(main, account_id)
    if tenancy.role_of(main, person.id, account_id) is None:
        if not person.is_admin:
            raise ProblemError(404, "not-found", "Account not found", None)
        with transaction(main):  # the administrator joins as an owner to look after it
            tenancy.add_member(main, account_id, person.id, "owner")
    if row["status"] != "active":
        raise ProblemError(403, "account-suspended", "This account is suspended", None)
    with transaction(main):
        logins.open_account(main, mb_session, person.id, account_id)
    assert person.csrf_token is not None
    return me_for(main, person.id, person.csrf_token, account_id)


@router.get("/all", summary="Every account on the install (administrator)")
def all_accounts(request: Request, main: MainDb, _: AdminPrincipal) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    rows = main.execute("SELECT * FROM accounts ORDER BY created_at").fetchall()
    return {"data": [tenancy.summary(settings, main, r) for r in rows]}


@router.post("", status_code=201, summary="Start a new account (administrator)")
def create_account(
    body: AccountCreate,
    request: Request,
    main: MainDb,
    person: AdminPrincipal,
    mb_session: SessionCookie = None,
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    account_id = tenancy.create(settings, main, body.name, person.id)
    if body.open and mb_session:
        with transaction(main):
            logins.open_account(main, mb_session, person.id, account_id)
    assert person.csrf_token is not None
    return me_for(main, person.id, person.csrf_token, account_id if body.open else person.account_id)


@router.patch("/{account_id}/status", summary="Suspend or reactivate an account (administrator)")
def set_status(account_id: str, body: AccountStatus, main: MainDb, _: AdminPrincipal) -> dict[str, Any]:
    tenancy.get(main, account_id)
    with transaction(main):
        main.execute("UPDATE accounts SET status = ? WHERE id = ?", (body.status, account_id))
    return {"id": account_id, "status": body.status}
