"""0.1–0.3: products, members signing in, and who has what."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient

from studioapps.members import access
from studioapps.members.config import Settings
from studioapps.members.db import connect, transaction

from .conftest import account_db, default_account, give, login, outbox, sign_in


def test_products_and_prices(client: TestClient, auth: dict[str, str], product: Any) -> None:
    book = product("The Cosmobiology Handbook")
    assert book["slug"] == "the-cosmobiology-handbook"
    assert product("The Cosmobiology Handbook")["slug"] == "the-cosmobiology-handbook-2"

    def price(**body: Any) -> Any:
        return client.post(f"/api/v1/products/{book['id']}/prices", json=body, headers=auth)

    assert price(kind="one_off", amount=4900).status_code == 201
    assert price(kind="free", access_days=30).json()["amount"] == 0
    assert price(kind="recurring", amount=1900, interval="month", trial_days=7).status_code == 201
    plan = price(kind="plan", amount=10000, payments=3).json()
    assert plan["interval"] == "month" and plan["payments"] == 3
    for bad in (
        {"kind": "one_off", "amount": 10},
        {"kind": "recurring", "amount": 900},
        {"kind": "plan", "amount": 900},
    ):
        assert price(**bad).status_code == 422
    assert client.delete(f"/api/v1/prices/{plan['id']}", headers=auth).status_code == 204
    prices = client.get(f"/api/v1/products/{book['id']}", headers=auth).json()["prices"]
    assert [p["active"] for p in prices] == [True, True, True, False]
    r = client.patch(f"/api/v1/products/{book['id']}", json={"status": "archived"}, headers=auth)
    assert r.json()["status"] == "archived"
    assert len(client.get("/api/v1/products", headers=auth).json()["data"]) == 1


def test_users_cannot_change_system_settings(client: TestClient) -> None:
    owner = {"X-CSRF-Token": login(client)}
    client.post(
        "/api/v1/users", json={"name": "Jo", "email": "jo@example.com", "password": "a long password"}, headers=owner
    )
    client.post("/api/v1/auth/logout", headers=owner)
    r = client.post("/api/v1/auth/login", json={"email": "jo@example.com", "password": "a long password"})
    jo = {"X-CSRF-Token": r.json()["csrf_token"]}
    assert client.post("/api/v1/products", json={"name": "Book"}, headers=jo).status_code == 201
    assert client.get("/api/v1/settings/smtp").status_code == 403
    assert client.put("/api/v1/settings/portal", json={"accent": "#112233"}, headers=jo).status_code == 403
    assert client.get("/api/v1/api-keys").status_code == 403


def test_member_signs_in_with_a_code(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    r = client.get("/my/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/my/signin")
    sign_in(client, settings, "SAM@example.com ", tz="America/New_York")
    page = client.get("/my/library")
    assert "Nothing here yet" in page.text and "no-store" in page.headers["cache-control"]
    assert 'data-zone="America/New_York"' in page.text
    csrf = sign_csrf(client)
    client.post("/my/tz", data={"tz": "Europe/London", "csrf": csrf})
    assert 'data-zone="Europe/London"' in client.get("/my/library").text
    client.post("/my/tz", data={"tz": "Not/A_Zone", "csrf": csrf})
    assert 'data-zone="Europe/London"' in client.get("/my/library").text
    client.post("/my/signout", data={"csrf": csrf})
    assert client.get("/my/", follow_redirects=False).status_code == 303


def sign_csrf(client: TestClient) -> str:
    import re

    found = re.search(r'name="csrf" value="([^"]+)"', client.get("/my/account").text)
    assert found
    return found.group(1)


def test_codes_give_nothing_away_and_run_out(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    unknown = client.post("/my/signin", data={"email": "nobody@example.com"})
    known = client.post("/my/signin", data={"email": "sam@example.com"})
    assert unknown.text.replace("nobody@", "sam@") == known.text and len(outbox(settings)) == 1
    code = outbox(settings)[-1]["subject"][:6]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert client.post("/my/code", data={"email": "sam@example.com", "code": wrong}).status_code == 422
    assert client.post("/my/code", data={"email": "sam@example.com", "code": code}).status_code == 422  # used up
    for _ in range(4):
        client.post("/my/signin", data={"email": "sam@example.com"})
    assert client.post("/my/signin", data={"email": "sam@example.com"}).status_code == 429
    conn = account_db(settings)
    conn.execute("UPDATE member_codes SET expires_at = '2020'")
    assert client.post("/my/code", data={"email": "sam@example.com", "code": code}).status_code == 422


def test_staff_and_member_sign_ins_are_separate(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    sign_in(client, settings)
    assert client.get("/api/v1/members").status_code == 401  # a member isn't staff
    client.cookies.clear()
    assert (
        client.post(
            "/api/v1/auth/setup",
            json={"name": "O", "email": "sam@example.com", "password": "a long password", "account": "A"},
        ).status_code
        == 200
    )
    assert client.get("/my/", follow_redirects=False).status_code == 303  # and staff aren't members


def test_a_second_account_has_its_own_member_area(client: TestClient, settings: Settings, member: Any) -> None:
    from studioapps.members import tenancy

    member()
    main = connect(settings.database_path)
    other = tenancy.create(settings, main, "Other", None)
    main.close()
    sign_in(client, settings)
    assert client.get("/my/").status_code == 200
    r = client.get(f"/a/{other}/my/", follow_redirects=False)
    assert r.status_code == 303 and f"/a/{other}/my/signin" in r.headers["location"]
    assert client.get("/a/acc_NOPE/my/").status_code == 404


def test_staff_give_and_end_access(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any
) -> None:
    sam, book, circle = member(), product("Handbook"), product("The Circle", type="membership")
    give(client, auth, sam, book)
    last = (date.today() + timedelta(days=30)).isoformat()
    seen = give(client, auth, sam, circle, ends_on=last, note="comp")
    assert {h["name"]: h["permanent"] for h in seen["access"]} == {"Handbook": True, "The Circle": False}
    csrf = sign_in(client, settings)
    page = client.get("/my/library").text
    assert "Your memberships" in page and "Your purchases" in page and "Active · ends" in page
    url = f"/api/v1/members/{sam['id']}/access/{circle['id']}"
    # Switched off, then on again.
    client.patch(url, json={"enabled": False, "note": "asked"}, headers=auth)
    assert "The Circle" not in client.get("/my/library").text
    client.patch(url, json={"enabled": True}, headers=auth)
    assert "The Circle" in client.get("/my/library").text
    # Ended yesterday: in the past, and the worker notes it.
    yesterday = (date.today() - timedelta(days=2)).isoformat()
    client.patch(url, json={"ends_on": yesterday}, headers=auth)
    page = client.get("/my/library").text
    assert "Past memberships (1)" in page and "Your memberships" not in page
    access.run(settings)
    access.run(settings)
    actions = [h["action"] for h in client.get(f"/api/v1/members/{sam['id']}", headers=auth).json()["history"]]
    assert actions == ["ended", "end changed", "enabled", "disabled", "given", "given"]
    # Permanent wins, and shows once.
    client.patch(url, json={"permanent": True}, headers=auth)
    give(client, auth, sam, circle, ends_on=last)
    page = client.get("/my/library").text
    assert page.count("<h3>The Circle") == 1 and "Your memberships" not in page
    client.patch(url, json={"remove": True}, headers=auth)
    assert "The Circle" not in client.get("/my/library").text
    assert csrf


def test_bulk(client: TestClient, auth: dict[str, str], member: Any, product: Any) -> None:
    people = [member(f"m{n}@example.com") for n in range(3)]
    book = product()
    ids = [p["id"] for p in people]

    def bulk(action: str) -> int:
        body = {"member_ids": ids, "product_id": book["id"], "action": action}
        return int(client.post("/api/v1/members/bulk-access", json=body, headers=auth).json()["done"])

    assert bulk("give") == 3
    found = client.get(f"/api/v1/members?product={book['id']}", headers=auth).json()["data"]
    assert len(found) == 3
    assert bulk("disable") == 3
    assert client.get(f"/api/v1/members?product={book['id']}", headers=auth).json()["data"] == []
    assert len(client.get("/api/v1/members?q=m1@", headers=auth).json()["data"]) == 1
    first = client.get("/api/v1/members?limit=2", headers=auth).json()
    rest = client.get(f"/api/v1/members?limit=2&cursor={first['next_cursor']}", headers=auth).json()
    assert [m["email"][:2] for m in first["data"] + rest["data"]] == ["m2", "m1", "m0"]


def test_view_as_member_is_read_only(client: TestClient, auth: dict[str, str], member: Any) -> None:
    sam = member(name="Sam <b>Lee</b>")
    url = client.post(f"/api/v1/members/{sam['id']}/view-as", headers=auth).json()["url"]
    path = url.removeprefix("http://localhost:8080")
    page = client.get(path)
    assert "You&#39;re seeing what" in page.text or "You're seeing what" in page.text
    assert "Sam &lt;b&gt;" in page.text  # names are escaped
    csrf = sign_csrf(client)
    r = client.post("/my/account", data={"name": "Changed", "csrf": csrf})
    assert r.status_code == 403
    assert client.get(path).status_code == 404  # once only
    seen = client.get(f"/api/v1/members/{sam['id']}", headers=auth).json()
    assert seen["name"].startswith("Sam") and any("viewed as member" in a["action"] for a in seen["audit"])


def test_changing_email_signs_the_old_one_out(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any
) -> None:
    sam = member()
    sign_in(client, settings)
    client.patch(f"/api/v1/members/{sam['id']}", json={"email": "New@example.com"}, headers=auth)
    assert client.get("/my/", follow_redirects=False).status_code == 303


def test_sign_in_link_survives_being_opened(client: TestClient, settings: Settings, member: Any) -> None:
    from studioapps.members.portal import make_link

    sam = member()
    conn = account_db(settings)
    with transaction(conn):
        link = make_link(conn, sam["id"], "http://localhost:8080/my").removeprefix("http://localhost:8080")
    assert default_account(settings)
    for _ in range(3):
        assert "Continue to your library" in client.get(link).text
    assert client.post(link, data={"tz": "Asia/Tokyo"}, follow_redirects=False).status_code == 303
    assert client.get("/my/").status_code == 200
    client.cookies.clear()
    assert "used or is too old" in client.get(link).text


def test_no_open_redirect(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    for bad in ("https://evil.example", "//evil.example", "/my/../evil", "/my//evil.example", "/api/v1/x"):
        client.cookies.clear()
        client.post("/my/signin", data={"email": "sam@example.com"})
        code = outbox(settings)[-1]["subject"][:6]
        conn = account_db(settings)
        conn.execute("DELETE FROM throttle")
        r = client.post(
            "/my/code", data={"email": "sam@example.com", "code": code, "next": bad}, follow_redirects=False
        )
        assert r.headers["location"] in ("/my/", "/my/../evil")


def test_email_goes_out_through_smtp(client: TestClient, settings: Settings, member: Any, fake_smtp: Any) -> None:
    from studioapps.members import mailout

    member()
    client.post("/my/signin", data={"email": "sam@example.com"})
    mailout.run(settings)
    assert fake_smtp.sent == []  # nowhere to send it yet: it waits
    conn = account_db(settings)
    conn.execute(
        "INSERT INTO settings VALUES ('smtp', ?, '')",
        (
            '{"host": "mail.example.com", "from_name": "Acme", "from_email": "hi@acme.example", "username": "u", "password": "secret"}',
        ),
    )
    mailout.run(settings)
    assert fake_smtp.sent[0]["From"] == "Acme <hi@acme.example>" and fake_smtp.sent[0]["To"] == "sam@example.com"
    mailout.run(settings)
    assert len(fake_smtp.sent) == 1


def test_members_a_page_at_a_time(client: TestClient, auth: dict[str, str], member: Any) -> None:
    made = [member(f"m{n}@example.com")["id"] for n in range(5)]
    one = client.get("/api/v1/members?limit=2&offset=2", headers=auth).json()
    assert [m["id"] for m in one["data"]] == [made[2], made[1]] and one["total"] == 5
    found = client.get("/api/v1/members?limit=2&offset=0&q=m4@", headers=auth).json()
    assert [m["id"] for m in found["data"]] == [made[4]] and found["total"] == 1
    assert "total" not in client.get("/api/v1/members?limit=2", headers=auth).json()
    assert client.get("/api/v1/members?offset=-1", headers=auth).status_code == 422


def test_whats_next(client: TestClient, auth: dict[str, str]) -> None:
    made = client.post("/api/v1/series", headers=auth, json={"title": "Evening class", "starts": "2099-01-01T19:00"})
    assert made.status_code == 201, made.text
    client.post("/api/v1/series", headers=auth, json={"title": "Long gone", "starts": "2020-01-01T19:00"})
    shown = client.get("/api/v1/dashboard", headers=auth).json()
    assert [(c["title"], c["series_id"]) for c in shown["coming"]] == [("Evening class", made.json()["id"])]
    assert shown["attention"] == []
