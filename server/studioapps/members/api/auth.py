"""/api/v1/auth: first-run setup, login, logout, and the current user.

All of this is in the main database. The first person to set up an install becomes its
administrator and the owner of its first account."""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Request, Response
from pydantic import EmailStr, Field

from .. import accounts, tenancy
from ..config import Settings
from ..db import transaction
from ..deps import MainDb, UserPrincipal
from ..errors import ProblemError
from ..schemas import Strict, normalise_email

router = APIRouter(prefix="/auth", tags=["Login"])
Password = Annotated[str, Field(min_length=1, max_length=200)]
SessionCookie = Annotated[str | None, Cookie(alias=accounts.SESSION_COOKIE)]


class SetupIn(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    email: EmailStr
    password: Password
    account: Annotated[str, Field(max_length=200)] = ""
    """A name for the first account, usually the business."""


class LoginIn(Strict):
    email: EmailStr
    password: Password


class PasswordChange(Strict):
    current_password: Password
    new_password: Password


class ProfileIn(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]


def cookie_path(request: Request) -> str:
    app: Settings = request.app.state.settings
    return app.base_path


def set_cookie(response: Response, request: Request, token: str) -> None:
    app: Settings = request.app.state.settings
    response.set_cookie(
        accounts.SESSION_COOKIE,
        token,
        max_age=int(accounts.SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=app.secure_cookies,
        samesite="lax",
        path=app.base_path,
    )


def me_for(main: sqlite3.Connection, user_id: str, csrf_token: str, account_id: str | None) -> dict[str, Any]:
    """The logged-in person, the accounts they can open, and the one that's open."""
    row = main.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    mine = tenancy.for_user(main, user_id)
    current = next((a for a in mine if a["id"] == account_id), None)
    return {"user": accounts.public_user(row), "csrf_token": csrf_token, "accounts": mine, "account": current}


def session_me(main: sqlite3.Connection, token: str) -> dict[str, Any]:
    session = accounts.load_session(main, token)
    assert session is not None
    return me_for(main, session.user_id, session.csrf_token, session.account_id)


@router.get("/status", summary="Is setup needed, and who is logged in?")
def status(request: Request, conn: MainDb, mb_session: SessionCookie = None) -> dict[str, Any]:
    """Public. The web app calls this first to choose between the setup, login and main screens.
    Behind StudioHub (`hub`) there's no setup or login here: the hub signs people in."""
    app: Settings = request.app.state.settings
    session = accounts.load_session(conn, mb_session) if mb_session else None
    return {
        "setup_required": not app.hub and accounts.user_count(conn) == 0,
        "hub": app.hub,
        "user": me_for(conn, session.user_id, session.csrf_token, session.account_id) if session else None,
    }


@router.post("/setup", summary="Set up the install: its administrator and first account")
def setup(body: SetupIn, request: Request, response: Response, conn: MainDb) -> dict[str, Any]:
    """Only works while the install has nobody who can log in."""
    email = normalise_email(body.email)
    problem = accounts.password_problem(body.password, email)
    if problem:
        raise ProblemError(422, "weak-password", "Choose a stronger password", problem)
    app: Settings = request.app.state.settings
    with transaction(conn):
        if accounts.user_count(conn):
            raise ProblemError(
                409, "already-set-up", "Already set up", "This install already has someone who can log in."
            )
        user_id = accounts.create_user(conn, email=email, name=body.name, password=body.password, is_admin=True)
    tenancy.create(app, conn, body.account.strip() or "My business", user_id)
    with transaction(conn):
        token = accounts.start_session(conn, user_id)
    set_cookie(response, request, token)
    return session_me(conn, token)


@router.post("/login", summary="Log in")
def login(body: LoginIn, request: Request, response: Response, conn: MainDb) -> dict[str, Any]:
    throttle: accounts.LoginThrottle = request.app.state.login_throttle
    email = normalise_email(body.email)
    keys = (f"email:{email}", f"ip:{request.client.host if request.client else '-'}")
    if throttle.blocked(*keys):
        raise ProblemError(429, "too-many-attempts", "Too many attempts", "Wait 15 minutes and try again.")
    user = accounts.authenticate_password(conn, email, body.password)
    if user is None:
        throttle.failed(*keys)
        raise ProblemError(401, "bad-login", "Wrong email or password", None)
    throttle.succeeded(keys[0])
    with transaction(conn):
        token = accounts.start_session(conn, user["id"])
    set_cookie(response, request, token)
    return session_me(conn, token)


@router.post("/logout", status_code=204, summary="Log out")
def logout(
    request: Request, response: Response, conn: MainDb, _: UserPrincipal, mb_session: SessionCookie = None
) -> None:
    if mb_session:
        with transaction(conn):
            accounts.end_session(conn, mb_session)
    response.delete_cookie(accounts.SESSION_COOKIE, path=cookie_path(request))


@router.get("/me", summary="The logged-in user, their accounts and the open one")
def me(conn: MainDb, person: UserPrincipal) -> dict[str, Any]:
    assert person.csrf_token is not None
    return me_for(conn, person.id, person.csrf_token, person.account_id)


@router.patch("/me", summary="Change your name")
def update_me(body: ProfileIn, conn: MainDb, person: UserPrincipal) -> dict[str, Any]:
    with transaction(conn):
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (body.name, person.id))
    assert person.csrf_token is not None
    return me_for(conn, person.id, person.csrf_token, person.account_id)


@router.post("/password", status_code=204, summary="Change your password")
def change_password(
    body: PasswordChange, conn: MainDb, person: UserPrincipal, mb_session: SessionCookie = None
) -> None:
    """Also logs out every other session of this login."""
    row = conn.execute("SELECT email, password_hash FROM users WHERE id = ?", (person.id,)).fetchone()
    if not accounts.check_password(body.current_password, row["password_hash"]):
        raise ProblemError(422, "bad-password", "Current password is wrong", None)
    problem = accounts.password_problem(body.new_password, row["email"])
    if problem:
        raise ProblemError(422, "weak-password", "Choose a stronger password", problem)
    with transaction(conn):
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (accounts.hash_password(body.new_password), person.id),
        )
        accounts.end_other_sessions(conn, person.id, mb_session)
