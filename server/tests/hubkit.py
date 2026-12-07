"""Members behind a pretend StudioHub, for tests: the gateway's headers, the hub's signed calls."""

from __future__ import annotations

import base64
import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from studioapps.members import hub, hubevents, tenancy
from studioapps.members.app import create_app
from studioapps.members.config import Settings
from studioapps.members.db import connect

KEY = Ed25519PrivateKey.generate()
KID = "kid_test"
CSRF = "hub-csrf-token"
IDS = {"acme": "acc_01JACMEBAKERY0000000000000", "zenith": "acc_01JZENITHSHOP000000000000"}
HUB_USERS: dict[str, Any] = {"users": []}
API = "/members/api/v1"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def token(aud: str = "members", exp_in: int = 120, key: Ed25519PrivateKey = KEY, **claims: Any) -> str:
    """A token the way StudioHub signs its calls (studiohub/jws.py)."""
    issued = int(time.time())
    parts = [
        _b64(json.dumps(p, separators=(",", ":")).encode())
        for p in (
            {"alg": "EdDSA", "typ": "JWT", "kid": KID},
            {"aud": aud, "iat": issued, "exp": issued + exp_in, **claims},
        )
    ]
    signing_input = ".".join(parts)
    return f"{signing_input}.{_b64(key.sign(signing_input.encode()))}"


def signed(**claims: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(**claims)}"}


def visitor(account: str = "acme") -> dict[str, str]:
    """What the gateway sends for a public path: the account, and nobody signed in."""
    return {"X-Studio-Account": account, "X-Studio-Account-Id": IDS[account]}


def person(
    account: str = "acme", user: str = "usr_ada", role: str = "owner", email: str = "Ada@Example.com"
) -> dict[str, str]:
    """The headers the gateway adds for a signed-in person, and the security token the page
    sends back on changes (which the gateway has already checked)."""
    return {
        **visitor(account),
        "X-Studio-User": user,
        "X-Studio-Email": email,
        "X-Studio-Name": "Ada%20Lovelace" if user == "usr_ada" else "Ben%20Baker",
        "X-Studio-Role": role,
        "X-Studio-Csrf": CSRF,
        "X-CSRF-Token": CSRF,
    }


@pytest.fixture(autouse=True)
def _fresh() -> Iterator[None]:
    yield
    hub._ready.clear()
    tenancy._hub_names.clear()
    HUB_USERS["users"] = []
    hubevents.enabled = False
    hubevents._waiting.clear()


@pytest.fixture
def behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    jwks = {"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": KID,
                      "x": _b64(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))}]}  # fmt: skip

    def fake_hub(url: str, credential: str = "") -> dict[str, Any]:
        if url == "http://hub:8090/.well-known/jwks.json":
            return jwks
        assert credential == "shc_secret"
        if url.endswith("/settings"):
            return {"changed": False}
        assert url == "http://hub:8090/_hub/api/apps/members/accounts/acme/users"
        return HUB_USERS

    monkeypatch.setattr(hub, "_get_json", fake_hub)
    monkeypatch.setattr(hub, "report_started", lambda settings: None)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text('<!doctype html><head><base href="%BASE%"></head><body></body>')
    return Settings(
        data_dir=tmp_path / "data",
        base_url="https://{account}.getstudioapps.test",
        base_path="/members/",
        web_dir=web,
        hub=True,
        hub_url="http://hub:8090",
        app_credential="shc_secret",
        gateway_ips=("testclient",),
    )


@pytest.fixture
def app(behind: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(behind), base_url="http://members-app:8080") as client:
        yield client


def provision(app: TestClient, account: str = "acme", name: str = "") -> None:
    body = {"account_id": IDS[account], **({"name": name} if name else {})}
    response = app.post(f"/_studio/accounts/{account}/provision", json=body, headers=signed())
    assert response.status_code == 200, response.text


def main_db(settings: Settings) -> sqlite3.Connection:
    return connect(settings.database_path)
