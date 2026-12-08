from __future__ import annotations

import json
import re
import smtplib
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from studioapps.members import tenancy
from studioapps.members.app import create_app
from studioapps.members.auth import create_key, parse_scopes
from studioapps.members.config import Place, Settings
from studioapps.members.db import connect, transaction


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:  # runs startup (migrations)
        yield test_client


def default_account(settings: Settings) -> Place:
    existing = tenancy.places(settings)
    if existing:
        return existing[0]
    main = connect(settings.database_path)
    try:
        account_id = tenancy.create(settings, main, "Test account", None)
    finally:
        main.close()
    return tenancy.place(settings, account_id)


@pytest.fixture
def make_key(settings: Settings, client: TestClient) -> Callable[[str], dict[str, str]]:
    def make(scopes: str = "read write") -> dict[str, str]:
        where = default_account(settings)
        conn = connect(settings.database_path)
        with transaction(conn):
            key = create_key(conn, where.account_id, "test", parse_scopes(scopes))
        conn.close()
        return {"Authorization": f"Bearer {key.token}"}

    return make


@pytest.fixture
def auth(make_key: Callable[[str], dict[str, str]]) -> dict[str, str]:
    return make_key("read write send")


@pytest.fixture
def product(client: TestClient, auth: dict[str, str]) -> Callable[..., dict[str, Any]]:
    def make(name: str = "The Handbook", **extra: Any) -> dict[str, Any]:
        r = client.post("/api/v1/products", json={"name": name, "status": "live", **extra}, headers=auth)
        assert r.status_code == 201, r.text
        result: dict[str, Any] = r.json()
        return result

    return make


@pytest.fixture
def member(client: TestClient, auth: dict[str, str]) -> Callable[..., dict[str, Any]]:
    def make(email: str = "sam@example.com", **extra: Any) -> dict[str, Any]:
        r = client.post("/api/v1/members", json={"email": email, **extra}, headers=auth)
        assert r.status_code == 201, r.text
        result: dict[str, Any] = r.json()
        return result

    return make


def account_db(settings: Settings) -> sqlite3.Connection:
    return connect(default_account(settings).database_path)


def outbox(settings: Settings) -> list[dict[str, Any]]:
    """Emails queued for members, oldest first."""
    conn = account_db(settings)
    try:
        return [json.loads(r["message"]) for r in conn.execute("SELECT message FROM mail_queue ORDER BY rowid")]
    finally:
        conn.close()


def sign_in(client: TestClient, settings: Settings, email: str = "sam@example.com", tz: str = "Australia/Perth") -> str:
    """Sign a member in with an emailed code. Returns their form token."""
    assert client.post("/my/signin", data={"email": email}).status_code == 200
    code = outbox(settings)[-1]["subject"][:6]
    r = client.post("/my/code", data={"email": email, "code": code, "tz": tz}, follow_redirects=False)
    assert r.status_code == 303, r.text
    found = re.search(r'name="csrf" value="([^"]+)"', client.get("/my/account").text)
    assert found
    return found.group(1)


def give(
    client: TestClient, auth: dict[str, str], member: dict[str, Any], product: dict[str, Any], **extra: Any
) -> Any:
    r = client.post(f"/api/v1/members/{member['id']}/access", json={"product_id": product["id"], **extra}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def login(client: TestClient, email: str = "owner@example.com", password: str = "correct horse battery") -> str:
    """Set up the install through the API and return the CSRF token (cookie kept by client)."""
    response = client.post(
        "/api/v1/auth/setup",
        json={"name": "Owner", "email": email, "password": password, "account": "Acme"},
    )
    assert response.status_code == 200, response.text
    token: str = response.json()["csrf_token"]
    return token


class FakeSMTP:
    sent: ClassVar[list[Any]] = []

    def __init__(self, host: str, port: int, timeout: int = 0) -> None:
        self.host = host

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def starttls(self, **_: Any) -> None:
        return None

    def login(self, user: str, password: str) -> None:
        if password != "secret":
            raise smtplib.SMTPAuthenticationError(535, b"bad")

    def send_message(self, message: Any) -> None:
        FakeSMTP.sent.append(message)


@pytest.fixture
def fake_smtp() -> Any:
    FakeSMTP.sent = []
    with mock.patch("smtplib.SMTP", FakeSMTP):
        yield FakeSMTP


@pytest.fixture
def price(client: TestClient, auth: dict[str, str], product: Any) -> Any:
    def make(
        name: str = "Handbook", kind: str = "one_off", amount: int = 4900, type: str = "digital", **extra: Any
    ) -> Any:
        p = product(name, type=type)
        r = client.post(
            f"/api/v1/products/{p['id']}/prices", json={"kind": kind, "amount": amount, **extra}, headers=auth
        )
        assert r.status_code == 201, r.text
        return r.json() | {"slug": p["slug"], "product": p}

    return make
