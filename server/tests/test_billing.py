"""0.6 to 0.8: buying, subscribing, paying by instalments, packs and refunds, with a pretend Stripe."""

from __future__ import annotations

import hashlib
import hmac
import itertools
import json
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest
from fastapi.testclient import TestClient

from studioapps.members import access, billing
from studioapps.members.config import Settings

from .conftest import account_db, give, outbox, sign_in

SECRET = "whsec_test"


class PretendStripe:
    def __init__(self, client: TestClient) -> None:
        self.client, self.calls, self.n = client, [], itertools.count(1)
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            return httpx.Response(500, json={"error": {"message": "down"}})
        assert request.headers["authorization"].startswith("Bearer sk_test_")
        assert request.headers["stripe-version"] == billing.VERSION
        path, form = request.url.path.removeprefix("/v1"), dict(parse_qsl(request.read().decode()))
        self.calls.append((request.method, path, form))
        if path == "/account":
            return httpx.Response(200, json={"id": "acct_1", "business_profile": {"name": "Acme Pty Ltd"}})
        if path == "/webhook_endpoints":
            return httpx.Response(200, json={"data": []} if request.method == "GET" else {"secret": SECRET})
        if path == "/checkout/sessions":
            return httpx.Response(200, json={"url": "https://checkout.stripe.com/c/1"})
        if path == "/billing_portal/sessions":
            return httpx.Response(200, json={"url": "https://billing.stripe.com/p/1"})
        return httpx.Response(200, json={"id": "ok"})

    def asked(self, method: str, path: str) -> list[dict[str, str]]:
        return [f for m, p, f in self.calls if (m, p) == (method, path)]

    # What Stripe reports
    def tell(self, kind: str, obj: dict[str, Any], event_id: str = "", secret: str = SECRET) -> httpx.Response:
        payload = json.dumps({"id": event_id or f"evt_{next(self.n)}", "type": kind, "data": {"object": obj}})
        t = int(time.time())
        v1 = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
        return self.client.post("/my/stripe/webhook", content=payload, headers={"Stripe-Signature": f"t={t},v1={v1}"})

    def bought(self, price: dict[str, Any], email: str = "sam@example.com", **extra: Any) -> dict[str, Any]:
        n = next(self.n)
        session = {
            "id": f"cs_{n}", "mode": "payment", "payment_status": "paid", "amount_total": price["amount"], "currency": "aud",
            "payment_intent": f"pi_{n}", "customer": "cus_1", "customer_details": {"email": email, "name": "Sam Lee"},
            "metadata": {"price": price["id"]}, **extra,
        }  # fmt: skip
        assert self.tell("checkout.session.completed", session).status_code == 204
        return session

    def subscribed(self, price: dict[str, Any], sub: str = "sub_1") -> None:
        self.bought(price, mode="subscription", subscription=sub, payment_intent=None)

    def invoice(
        self, price: dict[str, Any], days: int, sub: str = "sub_1", paid: bool = True, **extra: Any
    ) -> dict[str, Any]:
        n = next(self.n)
        end = int((datetime.now(UTC) + timedelta(days=days)).timestamp())
        obj = {
            "id": f"in_{n}", "subscription": sub, "amount_paid": price["amount"], "currency": "aud", "payment_intent": f"pi_{n}",
            "customer": "cus_1", "customer_email": "sam@example.com", "subscription_details": {"metadata": {"price": price["id"]}},
            "lines": {"data": [{"period": {"start": 1, "end": end}}]}, **extra,
        }  # fmt: skip
        r = self.tell("invoice.paid" if paid else "invoice.payment_failed", obj)
        assert r.status_code == 204, r.text
        return obj

    def refund(self, obj: dict[str, Any], amount: int | None = None) -> None:
        total = obj.get("amount_total") or obj.get("amount_paid")
        self.tell(
            "charge.refunded",
            {"payment_intent": obj["payment_intent"], "amount_refunded": amount or total, "refunded": amount is None},
        )


@pytest.fixture
def stripe(client: TestClient, auth: dict[str, str], monkeypatch: Any) -> Iterator[PretendStripe]:
    pretend = PretendStripe(client)
    monkeypatch.setattr(billing, "transport", httpx.MockTransport(pretend))
    r = client.post("/api/v1/settings/stripe/connect", json={"secret_key": "sk_test_abc"}, headers=auth)
    assert (
        r.status_code == 200 and r.json()["business"] == "Acme Pty Ltd" and r.json()["webhook_set"] is False
    )  # http here
    client.patch("/api/v1/settings/stripe", json={"webhook_secret": SECRET}, headers=auth)
    yield pretend


def held(client: TestClient, auth: dict[str, str], email: str = "sam@example.com") -> dict[str, dict[str, Any]]:
    found = client.get(f"/api/v1/members?q={email}", headers=auth).json()["data"]
    detail = client.get(f"/api/v1/members/{found[0]['id']}", headers=auth).json()
    return {h["name"]: h for h in detail["access"]}


def days_left(h: dict[str, Any]) -> float:
    return (datetime.fromisoformat(h["ends_at"]) - datetime.now(UTC)).total_seconds() / 86400


# ---------------------------------------------------------------------------
# 0.6


def test_a_stranger_buys_a_book(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price()
    page = client.get("/my/buy/handbook").text
    assert "$49 AUD" in page
    r = client.post("/my/buy/handbook", data={"price": p["id"]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://checkout.stripe.com/c/1"
    asked = stripe.asked("POST", "/checkout/sessions")[0]
    assert asked["mode"] == "payment" and asked["line_items[0][price_data][unit_amount]"] == "4900"
    assert asked["metadata[price]"] == p["id"] and asked["allow_promotion_codes"] == "true"
    session = stripe.bought(p)
    email = outbox(settings)[-1]
    assert email["to"] == "sam@example.com" and email["subject"] == "Your Handbook is ready"
    link = next(x for x in email["text"].split() if "/link/" in x).removeprefix("http://localhost:8080")
    assert client.post(link).status_code == 200  # signed in, at the library
    assert "Handbook" in client.get("/my/library").text and "$49 AUD" in client.get("/my/account").text
    dash = client.get("/api/v1/dashboard", headers=auth).json()
    assert dash["revenue"] == [{"currency": "AUD", "amount": 4900}] and dash["new_members"] == 1
    # Told twice (the same report, then another about the same session): one grant, one email.
    stripe.tell("checkout.session.completed", session)
    assert len(outbox(settings)) == 1
    # Refunded in Stripe: part of it changes nothing; all of it takes it away.
    stripe.refund(session, amount=1000)
    assert "Handbook" in client.get("/my/library").text
    stripe.refund(session)
    assert "Handbook" not in client.get("/my/library").text
    assert client.get("/api/v1/dashboard", headers=auth).json()["revenue"] == [{"currency": "AUD", "amount": 0}]


def test_reports_must_be_stripes(client: TestClient, settings: Settings, stripe: PretendStripe, price: Any) -> None:
    p = price()
    obj = {"id": "cs_x", "metadata": {"price": p["id"]}}
    assert stripe.tell("checkout.session.completed", obj, secret="whsec_wrong").status_code == 400
    assert client.post("/my/stripe/webhook", content=b"{}").status_code == 400
    payload, t = b"{}", int(time.time()) - 600
    v1 = hmac.new(SECRET.encode(), f"{t}.{{}}".encode(), hashlib.sha256).hexdigest()
    old = client.post("/my/stripe/webhook", content=payload, headers={"Stripe-Signature": f"t={t},v1={v1}"})
    assert old.status_code == 400  # replayed
    # Things in the same Stripe account that aren't Members': ignored.
    for kind in billing.HEARS:
        assert (
            stripe.tell(
                kind, {"id": "x", "metadata": {}, "subscription": "sub_other", "payment_status": "paid"}
            ).status_code
            == 204
        )
    assert outbox(settings) == []


def test_not_paid_yet_is_not_bought(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price()
    session = stripe.bought(p, payment_status="unpaid")
    assert client.get("/api/v1/members", headers=auth).json()["data"] == []
    stripe.tell("checkout.session.async_payment_succeeded", session | {"payment_status": "paid"})
    assert "Handbook" in held(client, auth)


def test_a_dispute_takes_it_away_and_winning_gives_it_back(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    session = stripe.bought(price())
    stripe.tell("charge.dispute.created", {"payment_intent": session["payment_intent"]})
    assert held(client, auth) == {}
    stripe.tell("charge.dispute.closed", {"payment_intent": session["payment_intent"], "status": "won"})
    assert held(client, auth)["Handbook"]["state"] == "active"


def test_free_things_are_taken_once(client: TestClient, settings: Settings, auth: dict[str, str], price: Any) -> None:
    p = price("Taster", kind="free", amount=0, access_days=30)
    assert "Free for 30 days" in client.get("/my/buy/taster").text  # needs no Stripe
    client.post("/my/buy/taster", data={"price": p["id"], "email": "new@example.com"})
    assert outbox(settings)[-1]["to"] == "new@example.com"
    assert 29 < days_left(held(client, auth, "new@example.com")["Taster"]) <= 30
    client.post("/my/buy/taster", data={"price": p["id"], "email": "new@example.com"})
    n = account_db(settings).execute("SELECT COUNT(*) FROM grants").fetchone()[0]
    assert n == 1


def test_not_for_sale(client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any) -> None:
    p, other = price(), price("Other")
    assert client.post("/my/buy/handbook", data={"price": other["id"]}).status_code == 404
    client.delete(f"/api/v1/prices/{p['id']}", headers=auth)
    assert client.post("/my/buy/handbook", data={"price": p["id"]}).status_code == 404
    client.patch(f"/api/v1/products/{other['product']['id']}", json={"status": "draft"}, headers=auth)
    assert client.get("/my/buy/other").status_code == 404


# ---------------------------------------------------------------------------
# 0.7


def test_a_monthly_membership_renews(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("The Circle", kind="recurring", amount=1900, interval="month", type="membership")
    stripe.subscribed(p)
    stripe.invoice(p, 30)
    assert 32.9 < days_left(held(client, auth)["The Circle"]) <= 33  # a month, and three days' grace
    sign_in(client, settings)
    assert "Active · renews" in client.get("/my/library").text
    assert client.post("/my/buy/the-circle", data={"price": p["id"]}).status_code == 409  # not twice
    stripe.invoice(p, 61)
    assert 63.9 < days_left(held(client, auth)["The Circle"]) <= 64
    # Cancelled, to the end of what's paid.
    stripe.tell("customer.subscription.updated", {"id": "sub_1", "status": "active", "cancel_at_period_end": True})
    assert 60.9 < days_left(held(client, auth)["The Circle"]) <= 61
    assert "Active · ends" in client.get("/my/library").text
    stripe.tell("customer.subscription.deleted", {"id": "sub_1"})
    assert held(client, auth)["The Circle"]["state"] == "active"


def test_whichever_report_comes_first(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("The Circle", kind="recurring", amount=1900, interval="month", type="membership")
    stripe.invoice(p, 30)
    stripe.subscribed(p)
    assert len(outbox(settings)) == 1
    conn = account_db(settings)
    assert conn.execute("SELECT COUNT(*) FROM grants").fetchone()[0] == 1
    assert 32.9 < days_left(held(client, auth)["The Circle"]) <= 33


def test_a_trial(client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any) -> None:
    p = price("The Circle", kind="recurring", amount=1900, interval="month", trial_days=7, type="membership")
    client.post("/my/buy/the-circle", data={"price": p["id"]}, follow_redirects=False)
    assert stripe.asked("POST", "/checkout/sessions")[0]["subscription_data[trial_period_days]"] == "7"
    stripe.bought(p, mode="subscription", subscription="sub_1", payment_status="no_payment_required", amount_total=0)
    stripe.invoice(p, 7, amount_paid=0)
    assert 9.9 < days_left(held(client, auth)["The Circle"]) <= 10
    stripe.invoice(p, 37)
    assert 39.9 < days_left(held(client, auth)["The Circle"]) <= 40
    assert len(client.get("/api/v1/orders", headers=auth).json()["data"]) == 1


def test_a_failed_card_ends_access_after_the_grace(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("The Circle", kind="recurring", amount=1900, interval="month", type="membership")
    stripe.subscribed(p)
    stripe.invoice(p, 0)  # paid until now
    stripe.invoice(p, 30, paid=False)
    assert 2.9 < days_left(held(client, auth)["The Circle"]) <= 3
    sign_in(client, settings)
    assert "Payment problem: update your card" in client.get("/my/library").text
    conn = account_db(settings)
    conn.execute("UPDATE grants SET ends_at = ?", (access.utc_in(minutes=-1),))
    assert "Past memberships" in client.get("/my/library").text
    # The card's fixed: they're back.
    stripe.invoice(p, 30)
    assert held(client, auth)["The Circle"]["state"] == "active"


def test_a_three_part_plan_becomes_permanent(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("Course", kind="plan", amount=10000, payments=3)
    stripe.subscribed(p)
    stripe.invoice(p, 30)
    billing.run(settings)
    cap = int(stripe.asked("POST", "/subscriptions/sub_1")[0]["cancel_at"])
    assert 85 < (cap - time.time()) / 86400 < 92  # after the third payment, before a fourth
    stripe.tell("customer.subscription.updated", {"id": "sub_1", "status": "active", "cancel_at": cap})
    stripe.invoice(p, 60)
    sign_in(client, settings)
    assert "Payment 2 of 3" in client.get("/my/library").text
    assert 62.9 < days_left(held(client, auth)["Course"]) <= 63  # the grace is still there
    stripe.down = True
    stripe.invoice(p, 90)
    assert held(client, auth)["Course"]["permanent"]
    billing.run(settings)  # Stripe's away: it's tried again
    stripe.down = False
    billing.run(settings)
    assert stripe.asked("DELETE", "/subscriptions/sub_1")
    stripe.tell("customer.subscription.deleted", {"id": "sub_1"})
    assert held(client, auth)["Course"]["permanent"]
    billing.run(settings)
    assert len(stripe.asked("DELETE", "/subscriptions/sub_1")) == 1


def test_a_plan_stopped_early_ends(client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any) -> None:
    p = price("Course", kind="plan", amount=10000, payments=3)
    stripe.subscribed(p)
    stripe.invoice(p, 30)
    stripe.tell("customer.subscription.deleted", {"id": "sub_1"})
    assert 29.9 < days_left(held(client, auth)["Course"]) <= 30


def test_switching_off_something_still_being_charged_for(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("The Circle", kind="recurring", amount=1900, interval="month", type="membership")
    stripe.subscribed(p)
    stripe.invoice(p, 30)
    h = held(client, auth)["The Circle"]
    assert h["billing"] == "charging"
    member = client.get("/api/v1/members", headers=auth).json()["data"][0]["id"]
    url = f"/api/v1/members/{member}/access/{p['product_id']}"
    client.patch(url, json={"enabled": False, "cancel_billing": True}, headers=auth)
    assert stripe.asked("DELETE", "/subscriptions/sub_1")
    assert held(client, auth)["The Circle"]["state"] == "disabled"


def test_refunding_an_old_payment_leaves_this_months(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("The Circle", kind="recurring", amount=1900, interval="month", type="membership")
    stripe.subscribed(p)
    first = stripe.invoice(p, 30)
    second = stripe.invoice(p, 60)
    stripe.refund(first)
    assert held(client, auth)["The Circle"]["state"] == "active"
    stripe.refund(second)
    assert held(client, auth) == {}
    stripe.invoice(p, 90)  # they paid again
    assert held(client, auth)["The Circle"]["state"] == "active"


def test_managing_billing(client: TestClient, settings: Settings, stripe: PretendStripe, price: Any) -> None:
    stripe.bought(price())
    csrf = sign_in(client, settings)
    r = client.post("/my/billing", data={"csrf": csrf}, follow_redirects=False)
    assert r.headers["location"] == "https://billing.stripe.com/p/1"
    assert stripe.asked("POST", "/billing_portal/sessions")[0]["customer"] == "cus_1"


def test_keys_are_never_shown(client: TestClient, auth: dict[str, str], stripe: PretendStripe) -> None:
    body = client.get("/api/v1/settings/stripe", headers=auth).text
    assert "sk_test" not in body and SECRET not in body


def test_connecting_sets_up_the_reports(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, settings: Settings
) -> None:
    made = billing.connect_key(account_db(settings), "sk_test_x", "https://members.example.com/my/stripe/webhook")
    assert made.webhook_secret == SECRET
    asked = stripe.asked("POST", "/webhook_endpoints")[0]
    assert asked["api_version"] == billing.VERSION and "invoice.paid" in asked.values()


# ---------------------------------------------------------------------------
# 0.8


def pack(client: TestClient, auth: dict[str, str], main: Any, extra: Any, **terms: Any) -> None:
    body = {"includes": [{"included_id": extra["id"], **terms}]}
    r = client.put(f"/api/v1/products/{main['id']}/includes", json=body, headers=auth)
    assert r.status_code == 200, r.text


def test_buy_a_and_get_b(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any, product: Any
) -> None:
    p, circle = price(), product("The Circle", type="membership")
    pack(client, auth, p["product"], circle, months=3)
    session = stripe.bought(p)
    now_held = held(client, auth)
    assert 88 < days_left(now_held["The Circle"]) < 93 and now_held["The Circle"]["included_with"] == "Handbook"
    assert "You also get The Circle" in outbox(settings)[-1]["text"]
    sign_in(client, settings)
    assert "Included with Handbook" in client.get("/my/library").text
    stripe.refund(session)
    assert held(client, auth) == {}


def test_a_bonus_is_added_to_the_end(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any, product: Any, member: Any
) -> None:
    p, circle, sam = price(), product("The Circle", type="membership"), member()
    pack(client, auth, p["product"], circle, days=90)
    give(client, auth, sam, circle, ends_on=(date.today() + timedelta(days=10)).isoformat())
    session = stripe.bought(p)
    assert 99 < days_left(held(client, auth)["The Circle"]) < 102
    stripe.refund(session)
    assert 9 < days_left(held(client, auth)["The Circle"]) < 12


def test_owned_already(
    client: TestClient,
    settings: Settings,
    auth: dict[str, str],
    stripe: PretendStripe,
    price: Any,
    product: Any,
    member: Any,
) -> None:
    p, other, sam = price(), product("Other"), member()
    pack(client, auth, p["product"], other)
    give(client, auth, sam, other)
    session = stripe.bought(p)
    assert account_db(settings).execute("SELECT COUNT(*) FROM grants").fetchone()[0] == 2
    stripe.refund(session)
    assert list(held(client, auth)) == ["Other"]


@pytest.mark.parametrize(("starts", "ends", "gets"), [(-1, 1, True), (0, 0, True), (1, 5, False), (-5, -1, False)])
def test_only_in_the_promotion(
    client: TestClient,
    auth: dict[str, str],
    stripe: PretendStripe,
    price: Any,
    product: Any,
    settings: Settings,
    starts: int,
    ends: int,
    gets: bool,
) -> None:
    from studioapps.members import clock

    today = clock.today(account_db(settings))
    p, other = price(), product("Other")
    pack(
        client,
        auth,
        p["product"],
        other,
        from_date=(today + timedelta(days=starts)).isoformat(),
        to_date=(today + timedelta(days=ends)).isoformat(),
    )
    stripe.bought(p)
    assert ("Other" in held(client, auth)) is gets


def test_staff_refund_keeping_the_bonus(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any, product: Any
) -> None:
    p, other = price(), product("Other")
    pack(client, auth, p["product"], other)
    session = stripe.bought(p)
    order = client.get("/api/v1/orders", headers=auth).json()["data"][0]
    r = client.post(f"/api/v1/orders/{order['id']}/refund", json={"keep_included": True}, headers=auth)
    assert (
        r.json()["status"] == "refunded"
        and stripe.asked("POST", "/refunds")[0]["payment_intent"] == session["payment_intent"]
    )
    stripe.refund(session)  # Stripe reports it too
    assert list(held(client, auth)) == ["Other"]
    assert client.post(f"/api/v1/orders/{order['id']}/refund", json={}, headers=auth).status_code == 409


def test_switching_off_a_pack(
    client: TestClient, auth: dict[str, str], stripe: PretendStripe, price: Any, product: Any
) -> None:
    p, other = price(), product("Other")
    pack(client, auth, p["product"], other)
    stripe.bought(p)
    assert held(client, auth)["Handbook"]["brings"] == ["Other"]
    member = client.get("/api/v1/members", headers=auth).json()["data"][0]["id"]
    url = f"/api/v1/members/{member}/access/{p['product_id']}"
    client.patch(url, json={"enabled": False, "with_included": True}, headers=auth)
    assert {h["state"] for h in held(client, auth).values()} == {"disabled"}


def test_months_end_sensibly() -> None:
    assert billing.add_months(datetime(2026, 1, 31), 1) == datetime(2026, 2, 28)
    assert billing.add_months(datetime(2026, 12, 7), 1) == datetime(2027, 1, 7)
    assert billing.add_months(datetime(2028, 2, 29), 12) == datetime(2029, 2, 28)


def test_each_paid_month_of_a_membership_gives_its_classes(
    client: TestClient, settings: Settings, auth: dict[str, str], stripe: PretendStripe, price: Any
) -> None:
    p = price("8 a month", kind="recurring", amount=12900, interval="month", type="membership")
    client.patch(f"/api/v1/products/{p['product_id']}", json={"credits": 8}, headers=auth)
    stripe.subscribed(p)
    stripe.invoice(p, 30)
    sam = client.get("/api/v1/members?q=sam@example.com", headers=auth).json()["data"][0]["id"]

    def left() -> int:
        got = client.get(f"/api/v1/members/{sam}/credits", headers=auth).json()["balance"]
        return int(got[0]["available"]) if got else 0

    assert left() == 8
    client.post(f"/api/v1/members/{sam}/credits", json={"change": -3, "note": "Used three"}, headers=auth)
    assert left() == 5
    stripe.invoice(p, 61)  # the next month: what's left of this one ends when it starts, 8 more for it
    got = client.get(f"/api/v1/members/{sam}/credits", headers=auth).json()
    batches = [h for h in got["history"] if h["action"] == "batch"]
    assert len(batches) == 2 and all(b["change"] == 8 for b in batches)
    assert left() == 5  # the new month hasn't started yet
