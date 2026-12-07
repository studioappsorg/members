"""0.12 to 0.14: reports made for one member, telling other apps, imports, hosted Stripe and privacy."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from studioapps.members import access, billing, deliveries, events
from studioapps.members.config import Settings

from .conftest import account_db, give, outbox, sign_in
from .test_billing import PretendStripe, held
from .test_billing import price as price
from .test_billing import stripe as stripe
from .test_content import made
from .test_learning import Course


class PretendApps:
    """Other apps, listening."""

    def __init__(self) -> None:
        self.heard: list[tuple[str, dict[str, Any], httpx.Headers]] = []
        self.answer: dict[str, Any] = {}
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.heard.append((str(request.url), json.loads(request.read()), request.headers))
        return httpx.Response(self.status, json=self.answer)

    @property
    def types(self) -> list[str]:
        return [body["type"] for _, body, _ in self.heard]


@pytest.fixture
def apps(monkeypatch: Any) -> PretendApps:
    pretend = PretendApps()
    monkeypatch.setattr(events, "transport", httpx.MockTransport(pretend))
    return pretend


# ---------------------------------------------------------------------------
# 0.12


def deliver(
    client: TestClient,
    auth: dict[str, str],
    order: str = "A1",
    email: str = "sam@example.com",
    data: bytes = b"%PDF-1",
    **extra: Any,
) -> Any:
    form = {"order_id": order, "email": email, "product": "natal-report", "title": "Natal Report", **extra}
    return client.post("/api/v1/deliveries", data=form, files={"file": ("natal.pdf", data)}, headers=auth)


def test_a_report_is_delivered(client: TestClient, settings: Settings, auth: dict[str, str], product: Any) -> None:
    product("Natal Report")
    assert deliver(client, auth).status_code == 201
    assert outbox(settings)[-1]["subject"] == "Natal Report is ready" and "/link/" in outbox(settings)[-1]["text"]
    assert deliver(client, auth).status_code == 200  # the same order: nothing changes
    assert len(outbox(settings)) == 1
    assert deliver(client, auth, "A2", data=b"%PDF-2").status_code == 201  # another, for the same person
    sign_in(client, settings)
    page = client.get("/my/library").text
    assert page.count("Your Natal Report") == 2 and "kept until" in page
    files = [d["file_id"] for d in client.get("/api/v1/deliveries", headers=auth).json()["data"]]
    assert client.get(f"/my/download/{files[0]}").content == b"%PDF-2"
    assert client.get("/api/v1/files", headers=auth).json()["data"] == []  # not among the business's files
    # Only theirs.
    client.post("/api/v1/members", json={"email": "pat@example.com"}, headers=auth)
    client.cookies.clear()
    sign_in(client, settings, "pat@example.com")
    assert client.get(f"/my/download/{files[0]}").status_code == 403


def test_bad_deliveries(client: TestClient, auth: dict[str, str], make_key: Any, product: Any) -> None:
    product("Natal Report")
    assert deliver(client, {}).status_code == 401
    assert deliver(client, make_key("read")).status_code == 403
    assert deliver(client, auth, product="nothing").status_code == 422
    assert deliver(client, auth, email="nobody").status_code == 422
    assert deliver(client, auth, data=b"").status_code == 413
    assert deliver(client, auth).status_code == 201
    assert deliver(client, auth, email="other@example.com").status_code == 409


def test_kept_for_a_year(
    client: TestClient, settings: Settings, auth: dict[str, str], product: Any, apps: PretendApps
) -> None:
    p = product("Natal Report")
    client.patch(f"/api/v1/products/{p['id']}", json={"maker_url": "https://maker.example/jobs"}, headers=auth)
    deliver(client, auth)
    csrf = sign_in(client, settings)
    conn = account_db(settings)

    def made_at(days: int) -> None:
        conn.execute("UPDATE deliveries SET made_at = ?", (access.utc_in(days=-days),))
        deliveries.run(settings)
        deliveries.run(settings)

    n = len(outbox(settings))
    made_at(300)
    assert len(outbox(settings)) == n
    made_at(340)
    assert len(outbox(settings)) == n + 1 and "Download Natal Report" in outbox(settings)[-1]["subject"]
    made_at(367)
    assert not [p for p in settings.data_dir.rglob("files/**/*") if p.is_file()]
    page = client.get("/my/library").text
    assert "Request a new copy" in page
    d = client.get("/api/v1/deliveries", headers=auth).json()["data"][0]
    client.post(f"/my/report/{d['id']}/again", data={"csrf": csrf})
    client.post(f"/my/report/{d['id']}/again", data={"csrf": csrf})
    assert "A new copy is on its way" in client.get("/my/library").text
    events.run(settings)
    assert apps.types == ["report.wanted_again"] and apps.heard[0][1]["data"]["order_id"] == "A1"
    assert deliver(client, auth, data=b"%PDF-new").status_code == 201
    assert client.get(f"/my/download/{d['file_id']}").content == b"%PDF-new"


def test_buying_one_asks_the_maker(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any, apps: PretendApps
) -> None:
    p = price("Natal Report")
    client.patch(f"/api/v1/products/{p['product_id']}", json={"maker_url": "https://maker.example/jobs"}, headers=auth)
    client.post("/my/buy/natal-report", data={"price": p["id"], "ref": "form-77"}, follow_redirects=False)
    assert stripe.asked("POST", "/checkout/sessions")[0]["metadata[ref]"] == "form-77"
    session = stripe.bought(p, metadata={"price": p["id"], "ref": "form-77"})
    assert "making your Natal Report" in outbox(settings)[-1]["subject"]
    events.run(settings)
    url, body, headers = apps.heard[0]
    assert url == "https://maker.example/jobs" and body["type"] == "report.ordered"
    job = body["data"]
    assert job["ref"] == "form-77" and job["person"]["email"] == "sam@example.com"
    assert job["deliver_to"] == "http://localhost:8080/api/v1/deliveries"
    secret = client.get("/api/v1/settings/deliveries", headers=auth).json()["secret"]
    t = int(headers["x-studio-signature"].split(",")[0][2:])
    assert headers["x-studio-signature"] == events.sign(secret, json.dumps(body).encode(), t)
    assert deliver(client, auth, job["order_id"]).status_code == 201
    sign_in(client, settings)
    assert "Your Natal Report" in client.get("/my/library").text
    stripe.refund(session)
    assert "Your Natal Report" not in client.get("/my/library").text


# ---------------------------------------------------------------------------
# 0.13


def test_webhooks(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any, apps: PretendApps
) -> None:
    hook = made(
        client.post(
            "/api/v1/webhooks",
            json={"url": "https://books.example/hook", "events": ["sale.paid", "sale.refunded"]},
            headers=auth,
        )
    )
    made(client.post("/api/v1/webhooks", json={"url": "https://all.example/hook"}, headers=auth))
    apps.answer = {"invoice_url": "https://books.example/inv/1"}
    session = stripe.bought(price())
    events.run(settings)
    books = [b for u, b, _ in apps.heard if "books" in u]
    assert [b["type"] for b in books] == ["sale.paid"] and books[0]["data"]["order"]["amount"] == 49.0
    assert {b["type"] for u, b, _ in apps.heard if "all" in u} == {"sale.paid", "member.joined"}
    # The accounting app's answer is the tax invoice.
    sign_in(client, settings)
    assert "https://books.example/inv/1" in client.get("/my/account").text
    stripe.refund(session)
    apps.status = 500
    events.run(settings)
    n = len(apps.heard)
    events.run(settings)
    assert len(apps.heard) == n  # not straight away again
    apps.status = 200
    account_db(settings).execute("UPDATE outgoing SET next_attempt_at = '2020'")
    events.run(settings)
    assert "sale.refunded" in [b["type"] for u, b, _ in apps.heard[n:] if "books" in u]
    assert "member.left" in apps.types
    assert hook["secret"].startswith("mbs_") and "secret" not in client.get(
        "/api/v1/webhooks", headers=auth
    ).text.replace("secret_", "")
    for bad in ("http://localhost/x", "http://127.0.0.1/x", "http://10.0.0.1/", "ftp://x"):
        assert client.post("/api/v1/webhooks", json={"url": bad}, headers=auth).status_code == 422
    assert client.delete(f"/api/v1/webhooks/{hook['id']}", headers=auth).status_code == 204


def test_everything_works_with_nothing_connected(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    stripe.bought(price())
    assert "Handbook" in held(client, auth)
    assert account_db(settings).execute("SELECT COUNT(*) FROM outgoing").fetchone()[0] == 0


def test_completing_a_course_is_told(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any, apps: PretendApps
) -> None:
    made(
        client.post(
            "/api/v1/webhooks", json={"url": "https://all.example/hook", "events": ["course.completed"]}, headers=auth
        )
    )
    c = Course(client, auth, product, certificate=True)
    give(client, auth, member(), c.product)
    csrf = sign_in(client, settings)
    for n in range(6):
        c.finish(n, csrf)
    events.run(settings)
    assert apps.types == ["course.completed"] and "/certificate/" in apps.heard[0][1]["data"]["certificate_url"]


def test_a_tax_invoice_made_later(client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any) -> None:
    stripe.bought(price())
    order = client.get("/api/v1/orders", headers=auth).json()["data"][0]["id"]
    assert (
        client.put(f"/api/v1/orders/{order}/invoice", json={"invoice_url": "javascript:x"}, headers=auth).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/v1/orders/{order}/invoice", json={"invoice_url": "https://b.example/1"}, headers=auth
        ).status_code
        == 204
    )
    assert client.get("/api/v1/orders", headers=auth).json()["data"][0]["invoice_url"] == "https://b.example/1"


def test_members_only_parts_of_a_page(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any
) -> None:
    book = product("Handbook")
    assert client.get("/my/have/handbook").json() == {"signed_in": False, "has": False}
    sam = member()
    sign_in(client, settings)
    assert client.get("/my/have/handbook").json() == {"signed_in": True, "has": False}
    give(client, auth, sam, book)
    r = client.get("/my/have/handbook", headers={"Origin": "https://evil.example"})
    assert r.json()["has"] and "access-control-allow-origin" not in r.headers


# ---------------------------------------------------------------------------
# 0.14


def send_csv(client: TestClient, auth: dict[str, str], text: str, path: str = "/import", **form: Any) -> Any:
    return client.post(f"/api/v1/members{path}", files={"file": ("m.csv", text.encode())}, data=form, headers=auth)


def test_import(client: TestClient, settings: Settings, auth: dict[str, str], product: Any, apps: PretendApps) -> None:
    made(client.post("/api/v1/webhooks", json={"url": "https://all.example/hook"}, headers=auth))
    product("The Handbook")
    product("The Circle", type="membership")
    rows = [
        f"m{n}@example.com,Person {n},{'The Handbook; the-circle' if n % 2 else 'The Circle'},2036-06-30"
        for n in range(500)
    ]
    rows[10], rows[20], rows[30], rows[40] = (
        "nobody,X,The Circle,",
        ",X,,",
        "a@example.com,X,Nonsense,",
        "b@example.com,X,The Circle,30/6/27",
    )
    text = "﻿Email,Full Name,Product,Ends On\r\n" + "\r\n".join(rows) + "\r\n\r\n"
    seen = made(send_csv(client, auth, text, "/import/preview"))
    assert seen["members"] == 496 and seen["problem_count"] == 4
    assert [p["line"] for p in seen["problems"]] == [12, 22, 32, 42]
    assert client.get("/api/v1/members", headers=auth).json()["data"] == []
    done = made(send_csv(client, auth, text))
    assert done["added"] == 496 and outbox(settings) == []
    events.run(settings)
    assert apps.heard == []  # nor does it set anything off
    again = made(send_csv(client, auth, text))
    assert (again["added"], again["given"]) == (0, 0)
    assert set(held(client, auth, "m1@example.com")) == {"The Handbook", "The Circle"}


def test_import_with_a_welcome(client: TestClient, settings: Settings, auth: dict[str, str]) -> None:
    made(send_csv(client, auth, "First Name,Last Name,Email Address\nSam,Lee,sam@example.com\n", welcome="true"))
    assert [m["to"] for m in outbox(settings)] == ["sam@example.com"]
    assert client.get("/api/v1/members", headers=auth).json()["data"][0]["name"] == "Sam Lee"


def test_bad_imports(client: TestClient, auth: dict[str, str]) -> None:
    assert send_csv(client, auth, "").status_code == 422
    assert send_csv(client, auth, "a,b\n1,2\n").status_code == 422
    assert "email,name" in client.get("/api/v1/members/import-template", headers=auth).text


def test_hosted_businesses_connect_their_own_stripe(
    client: TestClient, settings: Settings, auth: dict[str, str], product: Any, monkeypatch: Any
) -> None:
    monkeypatch.setenv("MEMBERS_STRIPE_PLATFORM_KEY", "sk_test_platform")
    monkeypatch.setenv("MEMBERS_STRIPE_CONNECT_SECRET", "whsec_connect")
    calls: list[tuple[str, str, str]] = []
    charges = {"on": False}

    def stripe_(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1")
        calls.append((request.method, path, request.headers.get("stripe-account", "")))
        assert request.headers["authorization"] == "Bearer sk_test_platform"
        if path == "/accounts":
            return httpx.Response(200, json={"id": "acct_acme"})
        if path == "/accounts/acct_acme":
            return httpx.Response(200, json={"charges_enabled": charges["on"], "business_profile": {"name": "Acme"}})
        return httpx.Response(
            200, json={"url": "https://connect.stripe.com/x" if "link" in path else "https://checkout.stripe.com/x"}
        )

    monkeypatch.setattr(billing, "transport", httpx.MockTransport(stripe_))
    assert (
        client.post("/api/v1/settings/stripe/connect", json={"secret_key": "sk_test_mine"}, headers=auth).status_code
        == 409
    )
    p = product()
    price = made(
        client.post(f"/api/v1/products/{p['id']}/prices", json={"kind": "one_off", "amount": 4900}, headers=auth)
    )
    assert made(client.post("/api/v1/settings/stripe/onboard", headers=auth))["url"].startswith(
        "https://connect.stripe.com"
    )
    made(client.post("/api/v1/settings/stripe/onboard", headers=auth))  # come back to finish: the same account
    assert [c[1] for c in calls].count("/accounts") == 1
    assert "can't be bought just yet" in client.get("/my/buy/the-handbook").text.replace("&#39;", "'")
    charges["on"] = True
    assert client.get("/api/v1/settings/stripe", headers=auth).json()["can_charge"]
    r = client.post("/my/buy/the-handbook", data={"price": price["id"]}, follow_redirects=False)
    assert r.status_code == 303 and calls[-1] == ("POST", "/checkout/sessions", "acct_acme")  # paid to them

    def tell(account: str, event_id: str, secret: str = "whsec_connect", where: str = "connect") -> int:
        obj = {"id": f"cs_{event_id}", "mode": "payment", "payment_status": "paid", "amount_total": 4900, "currency": "aud", "payment_intent": "pi",
               "customer_details": {"email": "sam@example.com"}, "metadata": {"price": price["id"]}}  # fmt: skip
        payload = json.dumps(
            {"id": event_id, "type": "checkout.session.completed", "account": account, "data": {"object": obj}}
        )
        t = int(time.time())
        v1 = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
        return client.post(
            f"/my/stripe/{where}", content=payload, headers={"Stripe-Signature": f"t={t},v1={v1}"}
        ).status_code

    assert tell("acct_acme", "e0", "wrong") == 400
    assert tell("acct_acme", "e0", "", "webhook") == 400  # no own webhook here, and no blank secret
    assert tell("acct_other", "e1") == 204
    assert client.get("/api/v1/members", headers=auth).json()["data"] == []
    assert tell("acct_acme", "e2") == 204
    assert "The Handbook" in held(client, auth)


def test_a_member_can_have_their_data(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    stripe.bought(price())
    member = client.get("/api/v1/members", headers=auth).json()["data"][0]["id"]
    client.patch(f"/api/v1/members/{member}", json={"notes": "Difficult customer"}, headers=auth)
    sign_in(client, settings)
    r = client.get("/my/my-data")
    assert r.json()["payments"][0]["amount"] == 4900 and r.json()["you"]["email"] == "sam@example.com"
    assert "Difficult" not in r.text and "attachment" in r.headers["content-disposition"]


def test_deleting_a_member(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any, product: Any
) -> None:
    sub = price("The Circle", kind="recurring", amount=1900, interval="month", type="membership")
    product("Natal Report")
    stripe.subscribed(sub)
    stripe.invoice(sub, 30)
    deliver(client, auth)
    sign_in(client, settings)
    member = client.get("/api/v1/members", headers=auth).json()["data"][0]["id"]
    assert client.delete(f"/api/v1/members/{member}", headers=auth).status_code == 204
    assert stripe.asked("DELETE", "/subscriptions/sub_1")  # no longer charged
    assert client.get("/my/", follow_redirects=False).status_code == 303  # signed out
    assert client.get("/api/v1/members", headers=auth).json()["data"] == []
    assert client.get(f"/api/v1/members/{member}", headers=auth).status_code == 404
    assert (
        client.get("/api/v1/dashboard", headers=auth).json()["revenue"][0]["amount"] == 1900
    )  # the books still add up
    assert not [p for p in settings.data_dir.rglob("files/**/*") if p.is_file()]
    conn = account_db(settings)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    dump = "\n".join(conn.iterdump())
    assert "sam@example.com" not in dump and "Sam Lee" not in dump
    # They can come back as someone new.
    client.post("/api/v1/members", json={"email": "sam@example.com"}, headers=auth)
    assert held(client, auth) == {}
