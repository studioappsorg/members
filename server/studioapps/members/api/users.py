"""/api/v1/users: the logins in the open account, and their roles.

Owners add people by email. Someone who can already log in to this install is simply
added; someone new gets a login with a starting password to pass on. An account always
keeps at least one owner."""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Response
from pydantic import EmailStr, Field

from .. import accounts, tenancy
from ..auth import Principal
from ..db import transaction
from ..deps import MainDb, OwnerKey, ReadKey
from ..errors import ProblemError, not_found
from ..schemas import Strict, normalise_email

router = APIRouter(prefix="/users", tags=["Users"])
Role = Literal["owner", "user"]


class UserCreate(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    email: EmailStr
    role: Role = "user"
    password: Annotated[str, Field(max_length=200)] = ""
    """A starting password, for someone who can't log in to this install yet."""


class UserUpdate(Strict):
    role: Role


def _account(who: Principal) -> str:
    assert who.account_id is not None
    return who.account_id


def _member(main: sqlite3.Connection, account_id: str, user_id: str) -> dict[str, Any]:
    found = next((m for m in tenancy.members(main, account_id) if m["id"] == user_id), None)
    if found is None:
        raise not_found("User", user_id)
    return found


@router.get("", summary="The logins in this account")
def list_users(main: MainDb, who: ReadKey) -> dict[str, Any]:
    """Also used to show record owners' names."""
    return {"data": tenancy.members(main, _account(who))}


@router.post("", status_code=201, summary="Add someone to this account (owners)")
def add_user(body: UserCreate, main: MainDb, who: OwnerKey) -> dict[str, Any]:
    account_id = _account(who)
    email = normalise_email(body.email)
    with transaction(main):
        row = main.execute("SELECT id FROM users WHERE email = ? AND hub_user_id IS NULL", (email,)).fetchone()
        new_login = row is None
        if new_login:
            problem = accounts.password_problem(body.password, email)
            if problem:
                raise ProblemError(422, "weak-password", "Choose a starting password", problem)
            user_id = accounts.create_user(main, email=email, name=body.name, password=body.password)
        else:
            user_id = row["id"]
            if tenancy.role_of(main, user_id, account_id):
                raise ProblemError(409, "already-member", "Already in this account", None)
        tenancy.add_member(main, account_id, user_id, body.role)
    return _member(main, account_id, user_id) | {"new_login": new_login}


@router.patch("/{user_id}", summary="Change someone's role (owners)")
def change_role(user_id: str, body: UserUpdate, main: MainDb, who: OwnerKey) -> dict[str, Any]:
    account_id = _account(who)
    member = _member(main, account_id, user_id)
    with transaction(main):
        if member["role"] == "owner" and body.role != "owner" and tenancy.owner_count(main, account_id) == 1:
            raise ProblemError(409, "last-owner", "An account needs at least one owner", None)
        tenancy.add_member(main, account_id, user_id, body.role)
    return _member(main, account_id, user_id)


@router.delete("/{user_id}", status_code=204, summary="Remove someone from this account (owners)")
def remove(user_id: str, main: MainDb, who: OwnerKey) -> Response:
    account_id = _account(who)
    member = _member(main, account_id, user_id)
    with transaction(main):
        if member["role"] == "owner" and tenancy.owner_count(main, account_id) == 1:
            raise ProblemError(409, "last-owner", "An account needs at least one owner", None)
        main.execute("DELETE FROM account_members WHERE account_id = ? AND user_id = ?", (account_id, user_id))
        main.execute(
            "UPDATE sessions SET account_id = NULL WHERE user_id = ? AND account_id = ?",
            (user_id, account_id),
        )
    return Response(status_code=204)
