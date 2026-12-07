"""Behind StudioHub: sign-in and the account come from the gateway, and only from it; each
account's data is in the hub's account folder and each request sees only its own account; the
member area works with nobody signed in; logging in, people and accounts are the hub's;
and the hub's own calls are signed."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from studioapps.members import hub, tenancy
from studioapps.members.app import create_app
from studioapps.members.auth import create_key, parse_scopes
from studioapps.members.config import Settings
from studioapps.members.db import _migrations, _statements, connect, migrate, now, transaction

from .hubkit import API, CSRF, HUB_USERS, IDS, main_db, person, provision, signed, token, visitor
from .hubkit import _fresh as _fresh
from .hubkit import app as app
from .hubkit import behind as behind

# ---------------------------------------------------------------------------
# Settings and folders


def test_settings_from_the_hub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name, value in {
        "STUDIO_HUB": "on",
        "STUDIO_BASE_PATH": "/members",
        "STUDIO_GATEWAY_IPS": "172.31.250.2, 10.0.0.9",
        "STUDIO_HUB_URL": "http://studiohub-app:8090/",
        "STUDIO_APP_CREDENTIAL": "shc_x",
        "MEMBERS_BASE_PATH": "/ignored/",  # the hub decides
        "MEMBERS_BASE_URL": "https://{account}.getstudioapps.com/members",
        "MEMBERS_DATA_DIR": str(tmp_path),
    }.items():
        monkeypatch.setenv(name, value)
    settings = Settings.from_env()
    assert settings.hub and settings.base_path == "/members/" and settings.prefix == "/members"
    assert settings.gateway_ips == ("172.31.250.2", "10.0.0.9")
    assert settings.hub_url == "http://studiohub-app:8090" and settings.app_credential == "shc_x"
    assert settings.database_path == tmp_path / "_apps" / "members" / "members.db"
    where = settings.place(IDS["acme"], "acme")
    assert where.database_path == tmp_path / "acme" / "members" / "members.db"
    assert where.backup_dir == tmp_path / "acme" / "members" / "backups"
    # The address already ending in the path isn't doubled.
    assert where.app_url == "https://acme.getstudioapps.com/members/"
    assert where.public_base == "https://acme.getstudioapps.com/members/my"


def test_standalone_is_unchanged(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, base_url="https://members.example.com")
    assert settings.database_path == tmp_path / "members.db"
    assert settings.place(IDS["acme"]).database_path == tmp_path / "accounts" / IDS["acme"] / "members.db"


# ---------------------------------------------------------------------------
# The gateway


def test_only_the_gateway_may_say_who_someone_is(behind: Settings) -> None:
    elsewhere = dataclasses.replace(behind, gateway_ips=("172.31.250.2",))
    with TestClient(create_app(elsewhere)) as client:
        response = client.get(f"{API}/auth/status", headers=person())
        assert response.status_code == 403
        assert response.json()["type"].endswith("/not-through-gateway")
        # Docker's health check and the hub's own calls still work.
        assert client.get(f"{API}/health").status_code == 200
        assert client.get("/_studio/manifest").status_code == 200


def test_a_signed_in_person_works_in_the_hub_account(app: TestClient, behind: Settings) -> None:
    status = app.get(f"{API}/auth/status", headers=person()).json()
    assert status["hub"] is True and status["setup_required"] is False
    me = status["user"]
    assert me["user"]["email"] == "ada@example.com" and me["user"]["name"] == "Ada Lovelace"
    assert me["csrf_token"] == CSRF
    assert me["account"]["id"] == IDS["acme"] and me["account"]["role"] == "owner"
    assert me["account"]["name"] == "acme"
    # The account's data is in the hub's account folder; logins in the app's folder.
    assert (behind.data_dir / "acme" / "members" / "members.db").is_file()
    assert (behind.data_dir / "_apps" / "members" / "members.db").is_file()
    assert not (behind.data_dir / "accounts").exists()

    made = app.post(f"{API}/products", json={"name": "Jane"}, headers=person())
    assert made.status_code == 201, made.text
    listed = app.get(f"{API}/products", headers=person()).json()["data"]
    assert [p["name"] for p in listed] == ["Jane"]


def test_changes_need_the_hubs_security_token(app: TestClient) -> None:
    headers = {**person(), "X-CSRF-Token": "something else"}
    response = app.post(f"{API}/products", json={"name": "Jane"}, headers=headers)
    assert response.status_code == 403


def test_each_account_sees_only_its_own(app: TestClient) -> None:
    app.post(f"{API}/products", json={"name": "Jane"}, headers=person("acme")).raise_for_status()
    zenith = person("zenith", user="usr_ben", email="ben@zenith.test")
    assert app.get(f"{API}/products", headers=zenith).json()["data"] == []
    # A browser's own Members cookie counts for nothing: the session is the gateway's person.
    app.cookies.set("mb_session", "made-up")
    assert app.get(f"{API}/products", headers=person("acme")).json()["data"][0]["name"] == "Jane"


def test_the_same_email_in_two_accounts_is_two_people(app: TestClient, behind: Settings) -> None:
    app.get(f"{API}/auth/me", headers=person("acme", user="usr_a1", email="sam@example.com")).raise_for_status()
    app.get(f"{API}/auth/me", headers=person("zenith", user="usr_z1", email="sam@example.com")).raise_for_status()
    main = main_db(behind)
    try:
        rows = main.execute("SELECT hub_user_id FROM users WHERE email = 'sam@example.com'").fetchall()
    finally:
        main.close()
    assert sorted(r["hub_user_id"] for r in rows) == ["usr_a1", "usr_z1"]


def test_the_hub_role_is_used(app: TestClient) -> None:
    member = person(user="usr_ben", role="member", email="ben@example.com")
    me = app.get(f"{API}/auth/me", headers=member).json()
    assert me["account"]["role"] == "user"
    assert app.put(f"{API}/settings/portal", json={}, headers=member).status_code == 403
    # Made an owner in the hub: the next request says so.
    me = app.get(f"{API}/auth/me", headers=person(user="usr_ben", role="owner", email="ben@example.com")).json()
    assert me["account"]["role"] == "owner"


def test_no_account_named(app: TestClient) -> None:
    response = app.get(f"{API}/products", headers={"X-Studio-Account": "../etc", "X-Studio-Account-Id": "acc_x"})
    assert response.status_code == 404
    assert app.get(f"{API}/products").status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/auth/setup"),
        ("POST", "/auth/login"),
        ("POST", "/auth/logout"),
        ("POST", "/auth/password"),
        ("PATCH", "/auth/me"),
        ("POST", "/users"),
        ("PATCH", "/users/usr_x"),
        ("DELETE", "/users/usr_x"),
        ("POST", "/accounts"),
        ("GET", "/accounts/all"),
        ("POST", f"/accounts/{IDS['zenith']}/open"),
        ("PATCH", f"/accounts/{IDS['zenith']}/status"),
    ],
)
def test_the_hub_looks_after_sign_in_people_and_accounts(app: TestClient, method: str, path: str) -> None:
    response = app.request(method, API + path, headers=person(), json={})
    assert response.status_code == 409
    assert response.json()["type"].endswith("/managed-by-studiohub")


def test_people_are_listed_read_only(app: TestClient) -> None:
    app.get(f"{API}/auth/me", headers=person(user="usr_ben", role="member", email="ben@example.com"))
    users = app.get(f"{API}/users", headers=person()).json()["data"]
    assert sorted(u["email"] for u in users) == ["ada@example.com", "ben@example.com"]


def test_an_api_key_works_only_in_its_own_account(app: TestClient, behind: Settings) -> None:
    provision(app, "acme")
    provision(app, "zenith")
    main = main_db(behind)
    try:
        with transaction(main):
            key = create_key(main, IDS["acme"], "script", parse_scopes("read write"))
    finally:
        main.close()
    bearer = {"Authorization": f"Bearer {key.token}"}
    assert app.get(f"{API}/products", headers={**visitor("acme"), **bearer}).status_code == 200
    assert app.get(f"{API}/products", headers={**visitor("zenith"), **bearer}).status_code == 404


def test_the_member_area_works_with_nobody_signed_in_to_the_hub(app: TestClient) -> None:
    provision(app, "acme")
    provision(app, "zenith")
    app.post(f"{API}/members", json={"email": "sam@example.com"}, headers=person()).raise_for_status()
    assert app.get("/members/my/", headers=visitor("acme"), follow_redirects=False).status_code == 303
    page = app.post("/members/my/signin", data={"email": "sam@example.com"}, headers=visitor("acme"))
    assert "Check your email" in page.text and "/members/my/static/portal.css" in page.text
    # Only the account the gateway names, and only at /my/.
    assert app.get(f"/members/a/{IDS['acme']}/my/", headers=visitor("zenith")).status_code == 404
    url = app.get(f"{API}/settings/portal", headers=person()).json()["url"]
    assert url == "https://acme.getstudioapps.test/members/my"


def test_a_member_signed_in_to_one_account_is_nobody_in_another(app: TestClient, behind: Settings) -> None:
    for account in ("acme", "zenith"):
        provision(app, account)
        app.post(f"{API}/members", json={"email": "sam@example.com"}, headers=person(account)).raise_for_status()
    app.post("/members/my/signin", data={"email": "sam@example.com"}, headers=visitor("acme"))
    conn = connect(tenancy.place(behind, IDS["acme"]).database_path)
    code = json.loads(conn.execute("SELECT message FROM mail_queue").fetchone()[0])["subject"][:6]
    conn.close()
    r = app.post("/members/my/code", data={"email": "sam@example.com", "code": code}, headers=visitor("acme"),
                 follow_redirects=False)  # fmt: skip
    cookie = {"Cookie": r.headers["set-cookie"].split(";")[0]}
    assert app.get("/members/my/", headers={**visitor("acme"), **cookie}, follow_redirects=False).status_code == 200
    assert app.get("/members/my/", headers={**visitor("zenith"), **cookie}, follow_redirects=False).status_code == 303


def test_the_page_loads_the_hubs_bar(app: TestClient) -> None:
    page = app.get("/members/products", headers=person()).text
    assert '<script src="/_hub/bar.js" defer></script>' in page
    assert '<base href="/members/">' in page


# ---------------------------------------------------------------------------
# The hub's calls


def test_the_manifest(app: TestClient) -> None:
    manifest = app.get("/_studio/manifest").json()
    assert manifest["slug"] == "members" and manifest["contract"] == 2
    assert [r["id"] for r in manifest["roles"]] == ["owner", "user"]
    assert manifest["default_role"] == "user"
    assert manifest["public_paths"] == ["/my/"] and manifest["api_paths"] == ["/api/v1/"]
    assert all(s["link"].startswith("/members/") for s in manifest["stats"])
    assert app.get("/_studio/health").json()["status"] == "ok"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "Bearer not.a.token",
        f"Bearer {token(aud='forms')}",
        f"Bearer {token(exp_in=-60)}",
        f"Bearer {token(key=Ed25519PrivateKey.generate())}",
    ],
)
def test_the_hubs_calls_must_be_signed(app: TestClient, bad: str) -> None:
    response = app.post(
        "/_studio/accounts/acme/provision", json={"account_id": IDS["acme"]}, headers={"Authorization": bad}
    )
    assert response.status_code == 401


def test_provision_makes_the_account_with_the_hubs_name(app: TestClient, behind: Settings) -> None:
    provision(app, "acme", name="Acme Bakery")
    assert (behind.data_dir / "acme" / "members" / "members.db").is_file()
    main = main_db(behind)
    try:
        row = main.execute("SELECT * FROM accounts WHERE id = ?", (IDS["acme"],)).fetchone()
    finally:
        main.close()
    assert (row["name"], row["hub_name"], row["status"]) == ("Acme Bakery", "acme", "active")
    # An owner's own name for it stays.
    app.patch(f"{API}/accounts/current", json={"name": "Acme Bakery Ltd"}, headers=person()).raise_for_status()
    hub._ready.clear()
    provision(app, "acme", name="Acme Bakery")
    assert app.get(f"{API}/accounts/current", headers=person()).json()["name"] == "Acme Bakery Ltd"


def test_deprovision_stops_the_worker_for_the_account(app: TestClient, behind: Settings) -> None:
    provision(app, "acme")
    provision(app, "zenith")
    assert app.post("/_studio/accounts/zenith/deprovision", json={}, headers=signed()).status_code == 204
    main = main_db(behind)
    try:
        active = [p.account_id for p in tenancy.active_places(main, behind)]
    finally:
        main.close()
    assert active == [IDS["acme"]]
    assert tenancy.place(behind, IDS["acme"]).folder == behind.data_dir / "acme" / "members"
    provision(app, "zenith")
    main = main_db(behind)
    try:
        assert len(tenancy.active_places(main, behind)) == 2
    finally:
        main.close()


def test_people_from_the_hub(app: TestClient, behind: Settings) -> None:
    provision(app, "acme")
    doc = {"id": "usr_ben", "userName": "Ben@Example.com", "name": {"formatted": "Ben Baker"}, "role": "member"}
    put = app.put("/_studio/accounts/acme/users/usr_ben", json=doc, headers=signed())
    assert put.status_code == 200, put.text
    users = app.get(f"{API}/users", headers=person()).json()["data"]
    ben = next(u for u in users if u["email"] == "ben@example.com")
    assert (ben["name"], ben["role"], ben["active"]) == ("Ben Baker", "user", True)

    # Ben is signed in, then loses Members: switched off, his session gone, his name kept.
    app.get(f"{API}/auth/me", headers=person(user="usr_ben", role="member", email="ben@example.com"))
    assert app.delete("/_studio/accounts/acme/users/usr_ben", headers=signed()).status_code == 204
    main = main_db(behind)
    try:
        assert main.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (ben["id"],)).fetchone()[0] == 0
    finally:
        main.close()
    users = app.get(f"{API}/users", headers=person()).json()["data"]
    assert next(u for u in users if u["email"] == "ben@example.com")["active"] is False
    # Unknown accounts are refused.
    assert app.put("/_studio/accounts/nobody/users/usr_x", json=doc, headers=signed()).status_code == 404


def test_sync_matches_the_hubs_list(app: TestClient) -> None:
    app.get(f"{API}/auth/me", headers=person())  # Ada, owner
    app.get(f"{API}/auth/me", headers=person(user="usr_ben", role="member", email="ben@example.com"))
    HUB_USERS["users"] = [
        {"id": "usr_ada", "userName": "ada@example.com", "name": {"formatted": "Ada Lovelace"}, "role": "owner"},
        {"id": "usr_cy", "userName": "cy@example.com", "name": {"formatted": "Cy Young"}, "role": "member"},
    ]
    synced = app.post("/_studio/accounts/acme/sync", json={}, headers=signed())
    assert synced.json() == {"users": 2}
    users = {u["email"]: u["active"] for u in app.get(f"{API}/users", headers=person()).json()["data"]}
    assert users == {"ada@example.com": True, "ben@example.com": False, "cy@example.com": True}


def test_revoke_drops_the_session(app: TestClient, behind: Settings) -> None:
    app.get(f"{API}/auth/me", headers=person())
    assert app.post("/_studio/accounts/acme/sessions/revoke", json={"user_id": "usr_ada"}, headers=signed()).is_success
    main = main_db(behind)
    try:
        assert main.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    finally:
        main.close()
    # The next request makes it again.
    assert app.get(f"{API}/auth/me", headers=person()).status_code == 200


def test_stats(app: TestClient) -> None:
    app.post(f"{API}/members", json={"email": "j@example.com"}, headers=person()).raise_for_status()
    values = app.get("/_studio/accounts/acme/stats", headers=signed()).json()["stats"]
    assert values == {"members": 1, "new_members_week": 1, "taken_month": {"value": 0.0, "text": "$0 AUD"}}
    declared = {s["id"] for s in hub.MANIFEST["stats"]}
    assert declared == set(values)


def test_moving_logins_over(app: TestClient, behind: Settings) -> None:
    """Someone who logged in with a Members password: listed for the hub, linked by email when
    the hub sends them, and their password goes once they've chosen a StudioHub one."""
    provision(app, "acme")
    main = main_db(behind)
    try:
        with transaction(main):
            from studioapps.members import accounts

            local = accounts.create_user(main, email="old@example.com", name="Old Timer", password="a long password")
            tenancy.add_member(main, IDS["acme"], local, "owner")
    finally:
        main.close()
    listed = app.get("/_studio/accounts/acme/local-users", headers=signed()).json()["data"]
    assert listed == [{"id": local, "email": "old@example.com", "name": "Old Timer", "role": "owner"}]
    assert "password" not in json.dumps(listed)

    me = app.get(f"{API}/auth/me", headers=person(user="usr_old", email="old@example.com")).json()
    assert me["user"]["id"] == local  # the same login, so what's theirs stays theirs

    assert app.delete(f"/_studio/accounts/acme/local-users/{local}", headers=signed()).status_code == 204
    assert app.get("/_studio/accounts/acme/local-users", headers=signed()).json()["data"] == []
    assert app.delete(f"/_studio/accounts/acme/local-users/{local}", headers=signed()).status_code == 404


def test_a_remade_account_is_a_new_account(app: TestClient, behind: Settings) -> None:
    provision(app, "acme")
    app.post(f"{API}/products", json={"name": "Jane"}, headers=person()).raise_for_status()
    remade = "acc_01JACMEAGAIN00000000000000"
    hub._ready.clear()
    headers = {**person(), "X-Studio-Account-Id": remade}
    assert app.get(f"{API}/auth/me", headers=headers).json()["account"]["id"] == remade
    main = main_db(behind)
    try:
        old = main.execute("SELECT hub_name, status FROM accounts WHERE id = ?", (IDS["acme"],)).fetchone()
    finally:
        main.close()
    assert (old["hub_name"], old["status"]) == (None, "suspended")


# ---------------------------------------------------------------------------
# The main database's migration


def test_older_installs_keep_their_logins(tmp_path: Path) -> None:
    """002 rebuilds the users table: sessions and memberships, which point at it, stay."""
    settings = Settings(data_dir=tmp_path)
    tmp_path.mkdir(exist_ok=True)
    conn = connect(settings.database_path)
    try:
        conn.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        version, name, script = _migrations("studioapps.members.migrations_main")[0]
        for statement in _statements(script):
            conn.execute(statement)
        conn.execute("INSERT INTO schema_migrations VALUES (?, ?, ?)", (version, name, now()))
        conn.execute("INSERT INTO users (id, email, password_hash, created_at) VALUES ('usr_1', 'a@b.c', 'x', 'now')")
        conn.execute("INSERT INTO accounts (id, created_at) VALUES ('acc_1', 'now')")
        conn.execute("INSERT INTO account_members VALUES ('acc_1', 'usr_1', 'owner', 'now')")
        conn.execute("INSERT INTO sessions VALUES ('h', 'usr_1', 'acc_1', 'c', 'now', '2999-01-01', 'now')")
    finally:
        conn.close()
    migrate(settings)
    conn = connect(settings.database_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM account_members").fetchone()[0] == 1
        assert conn.execute("SELECT active FROM users").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):  # the install's own logins stay one per email
            conn.execute("INSERT INTO users (id, email, password_hash, created_at) VALUES ('usr_2', 'a@b.c', 'x', 'n')")
        conn.execute("DELETE FROM users WHERE id = 'usr_1'")  # and the links still work
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    finally:
        conn.close()
