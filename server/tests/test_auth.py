from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import login


def test_health(client: TestClient) -> None:
    body = client.get("/api/v1/health").json()
    assert body["status"] == "ok" and body["app"] == "members"


def test_setup_then_login_and_logout(client: TestClient) -> None:
    assert client.get("/api/v1/auth/status").json()["setup_required"] is True
    csrf = login(client)
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["is_admin"] is True and me["account"]["name"] == "Acme"
    assert me["account"]["role"] == "owner"
    # A second setup is refused.
    again = client.post("/api/v1/auth/setup", json={"name": "X", "email": "x@example.com", "password": "x" * 12})
    assert again.status_code == 409
    # Changes need the CSRF token.
    assert client.post("/api/v1/products", json={"name": "A"}).status_code == 403
    ok = client.post("/api/v1/products", json={"name": "A"}, headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 201
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "nope"})
    assert bad.status_code == 401
    good = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "correct horse battery"})
    assert good.status_code == 200


def test_weak_password_refused(client: TestClient) -> None:
    r = client.post("/api/v1/auth/setup", json={"name": "O", "email": "o@example.com", "password": "short"})
    assert r.status_code == 422


def test_users_and_roles(client: TestClient) -> None:
    csrf = {"X-CSRF-Token": login(client)}
    added = client.post(
        "/api/v1/users",
        json={"name": "Sam", "email": "sam@example.com", "password": "a long password"},
        headers=csrf,
    )
    assert added.status_code == 201 and added.json()["role"] == "user" and added.json()["new_login"]
    users = client.get("/api/v1/users").json()["data"]
    assert {u["email"] for u in users} == {"owner@example.com", "sam@example.com"}
    owner_id = next(u["id"] for u in users if u["role"] == "owner")
    # The last owner can't be demoted or removed.
    assert client.patch(f"/api/v1/users/{owner_id}", json={"role": "user"}, headers=csrf).status_code == 409
    assert client.delete(f"/api/v1/users/{owner_id}", headers=csrf).status_code == 409
    sam = added.json()["id"]
    assert client.patch(f"/api/v1/users/{sam}", json={"role": "owner"}, headers=csrf).json()["role"] == "owner"
    assert client.delete(f"/api/v1/users/{sam}", headers=csrf).status_code == 204


def test_accounts_switching(client: TestClient) -> None:
    csrf = {"X-CSRF-Token": login(client)}
    made = client.post("/api/v1/accounts", json={"name": "Second"}, headers=csrf)
    assert made.status_code == 201 and made.json()["account"]["name"] == "Second"
    client.post("/api/v1/products", json={"name": "Only in second"}, headers=csrf)
    first = next(a for a in made.json()["accounts"] if a["name"] == "Acme")
    switched = client.post(f"/api/v1/accounts/{first['id']}/open", headers=csrf)
    assert switched.json()["account"]["name"] == "Acme"
    assert client.get("/api/v1/products").json()["data"] == []
    assert len(client.get("/api/v1/accounts/all").json()["data"]) == 2


def test_api_keys(client: TestClient) -> None:
    csrf = {"X-CSRF-Token": login(client)}
    key = client.post("/api/v1/api-keys", json={"name": "script", "scopes": ["read"]}, headers=csrf).json()
    bearer = {"Authorization": f"Bearer {key['token']}"}
    assert client.get("/api/v1/products", headers=bearer).status_code == 200
    assert client.post("/api/v1/products", json={"name": "A"}, headers=bearer).status_code == 403
    assert client.delete(f"/api/v1/api-keys/{key['id']}", headers=csrf).status_code == 204
    assert client.get("/api/v1/products", headers=bearer).status_code == 401


def test_security_headers_and_web_app(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
