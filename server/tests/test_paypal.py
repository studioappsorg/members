"""Paying once with PayPal, with a pretend PayPal."""

from __future__ import annotations

import base64
import itertools
import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from studioapps.members import billing, paypal
from studioapps.members.config import Settings

from .conftest import account_db, outbox, sign_in
from .test_billing import held

ID, SECRET = "A" * 40, "E" * 40
HOOK = {
    "paypal-auth-algo": "SHA256withRSA", "paypal-cert-url": "https://api.paypal.com/cert", "paypal-transmission-id": "t",
    "paypal-transmission-sig": "good", "paypal-transmission-time": "2026-12-09T00:00:00Z",
}  # fmt: skip


class PretendPayPal:
    def __init__(self) -> None:
        self.orders: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str, Any]] = []
        self.n = itertools.count(1)
        self.live = False
        self.outcome = "COMPLETED"
        self.refuse = ""
        self.down = False
        self.hooks: list[dict[str, Any]] = []
        self.done: dict[str, dict[str, Any]] = {}
        self.expired = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        path, raw = request.url.path, request.read().decode()
        host = "api-m.paypal.com" if self.live else "api-m.sandbox.paypal.com"
        if path == "/v1/oauth2/token":
            right = request.headers["authorization"] == "Basic " + base64.b64encode(f"{ID}:{SECRET}".encode()).decode()
            if request.url.host != host or not right:
                return httpx.Response(401, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": f"tok{next(self.n)}", "expires_in": 32400})
        assert request.url.host == host and request.headers["authorization"].startswith("Bearer tok")
        if self.expired:
            self.expired = False
            return httpx.Response(401, json={"error": "invalid_token"})
        body = json.loads(raw) if raw else None
        self.calls.append((request.method, path, body))
        once = request.headers.get("paypal-request-id")
        if once and once in self.done:
            return httpx.Response(200, json=self.done[once])
        status, said = self.answer(request.method, path, body)
        if once and status < 300:
            self.done[once] = said
        return httpx.Response(status, json=said)

    def answer(self, method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
        if path == "/v1/notifications/webhooks":
            if method == "GET":
                return 200, {"webhooks": self.hooks}
            self.hooks.append({"id": f"WH{next(self.n)}", "url": body["url"]})
            return 201, self.hooks[-1]
        if path.startswith("/v1/notifications/webhooks/"):
            self.hooks = [h for h in self.hooks if not path.endswith(h["id"])]
            return 204, {}
        if path == "/v1/notifications/verify-webhook-signature":
            ok = body["transmission_sig"] == "good" and body["webhook_id"] == "WHOOK" and body["webhook_event"]["id"]
            return 200, {"verification_status": "SUCCESS" if ok else "FAILURE"}
        if path == "/v2/checkout/orders":
            id_ = f"PP{next(self.n)}"
            self.orders[id_] = {"id": id_, "status": "PAYER_ACTION_REQUIRED", "purchase_units": body["purchase_units"],
                                "back": body["payment_source"]["paypal"]["experience_context"]}  # fmt: skip
            go = {"rel": "payer-action", "href": f"https://www.sandbox.paypal.com/checkoutnow?token={id_}"}
            return 200, {"id": id_, "status": "PAYER_ACTION_REQUIRED", "links": [{"rel": "self", "href": "x"}, go]}
        if "/captures/" in path:
            if self.refuse:
                return 422, {"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": self.refuse, "description": "No."}]}
            return 201, {"id": "REF1", "status": "COMPLETED"}
        order = self.orders.get(path.split("/")[4])
        if order is None:
            return 404, {"name": "RESOURCE_NOT_FOUND", "message": "Gone"}
        if path.endswith("/capture"):
            if self.refuse:
                return 422, {"details": [{"issue": self.refuse, "description": "The card was declined."}]}
            unit = order["purchase_units"][0]
            unit["payments"] = {
                "captures": [{"id": f"CAP-{order['id']}", "status": self.outcome, "amount": unit["amount"]}]
            }
            order["status"] = "COMPLETED"
        return 200, {k: v for k, v in order.items() if k != "back"}

    def agree(self, location: str, email: str = "sam@example.com") -> str:
        """The buyer agrees at PayPal. Where they're sent back to."""
        order = self.orders[location.rpartition("token=")[2]]
        payer = {"email_address": email, "name": {"given_name": "Sam", "surname": "Lee"}}
        order |= {"status": "APPROVED", "payer": payer}
        return str(order["back"]["return_url"]).replace("http://localhost:8080", "")

    def asked(self, ending: str) -> int:
        return sum(1 for _, p, _ in self.calls if p.endswith(ending))


@pytest.fixture
def pretend(client: TestClient, auth: dict[str, str], monkeypatch: Any) -> Iterator[PretendPayPal]:
    p = PretendPayPal()
    paypal._tokens.clear()
    monkeypatch.setattr(paypal, "transport", httpx.MockTransport(p))
    r = client.post("/api/v1/settings/paypal/connect", json={"client_id": ID, "secret": SECRET}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json() == {"connected": True, "test_mode": True, "client_id": ID, "webhook_set": False, "heard_at": ""}
    yield p


def hook_on(settings: Settings) -> None:
    conn = account_db(settings)
    s = paypal.paypal_settings(conn).model_copy(update={"webhook_id": "WHOOK"})
    paypal.put_group(conn, "paypal", s)
    conn.commit()
    conn.close()


def tell(client: TestClient, kind: str, resource: dict[str, Any], id_: str = "", **headers: str) -> int:
    event = {"id": id_ or f"EV-{kind}-{json.dumps(resource)}", "event_type": kind, "resource": resource}
    return client.post("/my/paypal/webhook", content=json.dumps(event), headers={**HOOK, **headers}).status_code


def set_out(client: TestClient, p: dict[str, Any], **form: str) -> str:
    r = client.post(f"/my/buy/{p['slug']}", data={"price": p["id"], "pay": "paypal", **form}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def rows(settings: Settings, query: str) -> list[dict[str, Any]]:
    conn = account_db(settings)
    found = [dict(r) for r in conn.execute(query)]
    conn.close()
    return found


def place(settings: Settings) -> billing.Place:
    return billing.Place(account_db(settings), "Acme", "http://localhost:8080/my")


def test_a_stranger_buys_a_book(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    p = price()
    page = client.get("/my/buy/handbook")
    assert "Pay with PayPal" in page.text and "Pay by card" not in page.text  # no Stripe here
    assert "https://www.paypal.com" in page.headers["content-security-policy"]
    out = set_out(client, p, ref="spring")
    order = next(iter(pretend.orders.values()))
    unit = order["purchase_units"][0]
    assert unit["amount"] == {"currency_code": "AUD", "value": "49.00"} and unit["description"] == "Handbook"
    assert order["back"]["user_action"] == "PAY_NOW" and order["back"]["shipping_preference"] == "NO_SHIPPING"
    assert order["back"]["cancel_url"].endswith("/my/buy/handbook")
    assert not outbox(settings)
    thanks = client.get(pretend.agree(out, "Sam.Lee@Example.com"))
    assert thanks.status_code == 200 and "s…e@example.com" in thanks.text
    assert held(client, auth, "sam.lee@example.com")["Handbook"]["source"] == "paypal"
    sent = outbox(settings)
    assert len(sent) == 1 and "Handbook" in json.dumps(sent[0], default=str)
    [o] = client.get("/api/v1/orders", headers=auth).json()["data"]
    assert (o["amount"], o["currency"], o["provider"], o["can_refund"]) == (4900, "AUD", "paypal", True)
    assert rows(settings, "SELECT ref, payment_intent FROM orders") == [
        {"ref": "spring", "payment_intent": f"CAP-{order['id']}"}
    ]


def test_coming_back_twice_is_one_sale(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    p = price()
    back = pretend.agree(set_out(client, p))
    for _ in range(3):
        assert client.get(back).status_code == 200
    hook_on(settings)
    order = next(iter(pretend.orders))
    assert tell(client, "CHECKOUT.ORDER.APPROVED", {"id": order}) == 204
    assert tell(client, "PAYMENT.CAPTURE.COMPLETED", {"id": f"CAP-{order}", "supplementary_data": {"related_ids": {"order_id": order}}}) == 204  # fmt: skip
    assert pretend.asked("/capture") == 1
    assert len(rows(settings, "SELECT * FROM orders")) == 1 and len(outbox(settings)) == 1


def test_someone_signed_in_keeps_their_own_account(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any, member: Any
) -> None:  # fmt: skip
    member("sam@example.com")
    sign_in(client, settings, "sam@example.com")
    p = price()
    client.get(pretend.agree(set_out(client, p), "other@paypal.example"))
    assert "Handbook" in held(client, auth, "sam@example.com")
    assert client.get("/api/v1/members?q=other", headers=auth).json()["data"] == []


def test_not_agreeing_or_being_refused(
    client: TestClient, settings: Settings, pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    p = price()
    out = set_out(client, p)
    back = pretend.orders[out.rpartition("token=")[2]]["back"]["return_url"].replace("http://localhost:8080", "")
    r = client.get(back, follow_redirects=False)  # without agreeing to anything
    assert r.status_code == 303 and r.headers["location"] == "/my/buy/handbook?said=refused"
    assert pretend.asked("/capture") == 0
    back = pretend.agree(out)
    pretend.refuse = "INSTRUMENT_DECLINED"
    assert "didn't go through" in client.get(back).text
    assert rows(settings, "SELECT * FROM orders") == [] and rows(settings, "SELECT * FROM grants") == []
    pretend.refuse = ""  # they choose another card
    assert "emailing a link" in client.get(back).text
    assert client.get("/my/paypal/return?sale=made-up").status_code == 404
    assert client.get("/my/paypal/return").status_code == 404


def test_paypal_not_answering_is_put_right_later(
    client: TestClient, settings: Settings, pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    p = price()
    back = pretend.agree(set_out(client, p))
    pretend.down = True
    assert "still checking" in client.get(back).text
    pretend.down = False
    conn = account_db(settings)
    conn.execute("UPDATE paypal_sales SET created_at = ?", (paypal.access.utc_in(minutes=-10),))
    conn.commit()
    conn.close()
    assert paypal.check(place(settings)) == 1
    assert paypal.check(place(settings)) == 0
    assert len(rows(settings, "SELECT * FROM orders")) == 1


def test_never_coming_back(client: TestClient, settings: Settings, pretend: PretendPayPal, price: Any) -> None:
    p = price()
    pretend.agree(set_out(client, p))
    hook_on(settings)
    assert tell(client, "CHECKOUT.ORDER.APPROVED", {"id": next(iter(pretend.orders))}) == 204
    assert len(rows(settings, "SELECT * FROM orders")) == 1 and len(outbox(settings)) == 1


def test_a_payment_paypal_holds(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    p = price()
    pretend.outcome = "PENDING"
    back = pretend.agree(set_out(client, p))
    assert "still checking" in client.get(back).text
    assert rows(settings, "SELECT * FROM grants") == []
    assert [a["key"] for a in client.get("/api/v1/dashboard", headers=auth).json()["attention"]] == ["paypal"]
    order = next(iter(pretend.orders.values()))
    order["purchase_units"][0]["payments"]["captures"][0]["status"] = "COMPLETED"
    hook_on(settings)
    related = {"supplementary_data": {"related_ids": {"order_id": order["id"]}}}
    assert tell(client, "PAYMENT.CAPTURE.COMPLETED", {"id": "x", **related}) == 204
    assert len(rows(settings, "SELECT * FROM grants")) == 1
    assert client.get("/api/v1/dashboard", headers=auth).json()["attention"] == []


def test_a_different_amount_gives_nothing(
    client: TestClient, settings: Settings, pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    p = price()
    back = pretend.agree(set_out(client, p))
    next(iter(pretend.orders.values()))["purchase_units"][0]["amount"] = {"currency_code": "AUD", "value": "0.01"}
    client.get(back)
    assert rows(settings, "SELECT * FROM orders") == [] and rows(settings, "SELECT * FROM grants") == []


def bought(client: TestClient, pretend: PretendPayPal, p: dict[str, Any]) -> str:
    client.get(pretend.agree(set_out(client, p)))
    return f"CAP-{list(pretend.orders)[-1]}"


def refund_of(capture: str, total: str) -> dict[str, Any]:
    up = {"rel": "up", "href": f"https://api.paypal.com/v2/payments/captures/{capture}"}
    money = {"currency_code": "AUD", "value": total}
    return {"id": "R", "links": [{"rel": "self", "href": "x"}, up], "seller_payable_breakdown": {"total_refunded_amount": money}}  # fmt: skip


def test_staff_refund(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    capture = bought(client, pretend, price())
    [o] = client.get("/api/v1/orders", headers=auth).json()["data"]
    pretend.refuse = "REFUND_NOT_ALLOWED"
    r = client.post(f"/api/v1/orders/{o['id']}/refund", json={}, headers=auth)
    assert r.status_code == 502 and "No." in r.json()["detail"]
    assert "Handbook" in held(client, auth)
    pretend.refuse = ""
    assert client.post(f"/api/v1/orders/{o['id']}/refund", json={}, headers=auth).status_code == 200
    assert pretend.calls[-1][:2] == ("POST", f"/v2/payments/captures/{capture}/refund")
    assert held(client, auth) == {}
    hook_on(settings)  # PayPal then reports it too
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", refund_of(capture, "49.00")) == 204
    assert client.get("/api/v1/orders", headers=auth).json()["data"][0]["status"] == "refunded"


def test_a_refund_made_in_paypal(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    capture = bought(client, pretend, price())
    hook_on(settings)
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", refund_of(capture, "10.00")) == 204
    [o] = client.get("/api/v1/orders", headers=auth).json()["data"]
    assert (o["status"], o["refunded"]) == ("part_refunded", 1000) and "Handbook" in held(client, auth)
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", refund_of(capture, "49.00")) == 204
    assert held(client, auth) == {}
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", refund_of("CAP-other", "49.00")) == 204


@pytest.mark.parametrize("outcome", ["RESOLVED_SELLER_FAVOUR", "RESOLVED_BUYER_FAVOUR"])
def test_disputes(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any, outcome: str
) -> None:  # fmt: skip
    capture = bought(client, pretend, price())
    hook_on(settings)
    about = {"dispute_id": "D", "disputed_transactions": [{"seller_transaction_id": capture}]}
    assert tell(client, "CUSTOMER.DISPUTE.CREATED", about) == 204
    assert held(client, auth) == {}
    assert tell(client, "CUSTOMER.DISPUTE.RESOLVED", {**about, "dispute_outcome": {"outcome_code": outcome}}) == 204
    assert ("Handbook" in held(client, auth)) == (outcome == "RESOLVED_SELLER_FAVOUR")


def test_reports_must_be_paypals(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    capture = bought(client, pretend, price())
    news = refund_of(capture, "49.00")
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", news) == 400  # no reports set up
    hook_on(settings)
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", news, **{"paypal-transmission-sig": "forged"}) == 400
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", news, **{"paypal-transmission-sig": ""}) == 400
    for junk in (b"", b"[]", b"\xff", b'{"a": 1} , "webhook_id": "x"'):
        assert client.post("/my/paypal/webhook", content=junk, headers=HOOK).status_code == 400
    pretend.down = True
    assert tell(client, "PAYMENT.CAPTURE.REFUNDED", news) == 503
    pretend.down = False
    assert "Handbook" in held(client, auth)


def test_connecting(
    client: TestClient, settings: Settings, auth: dict[str, str], pretend: PretendPayPal, monkeypatch: Any
) -> None:  # fmt: skip
    url = "/api/v1/settings/paypal"
    pretend.live = True
    r = client.post(f"{url}/connect", json={"client_id": ID, "secret": SECRET}, headers=auth)
    assert r.json()["test_mode"] is False
    assert SECRET not in r.text and SECRET not in client.get(url, headers=auth).text
    r = client.post(f"{url}/connect", json={"client_id": ID, "secret": "X" * 40}, headers=auth)
    assert r.status_code == 422 and client.get(url, headers=auth).json()["connected"]  # the old ones stay
    pretend.down = True
    paypal._tokens.clear()
    assert client.post(f"{url}/connect", json={"client_id": ID, "secret": SECRET}, headers=auth).status_code == 502
    pretend.down = False
    # With a secure address, PayPal is told where to report, and only once.
    for _ in range(2):
        s = paypal.connect_account(ID, SECRET, "https://x.example/my/paypal/webhook")
    assert s.webhook_id == pretend.hooks[0]["id"] and len(pretend.hooks) == 1
    assert client.delete(url, headers=auth).json()["connected"] is False


def test_only_owners_see_it(client: TestClient, make_key: Any) -> None:
    for method, path in (("GET", ""), ("DELETE", ""), ("POST", "/connect")):
        assert client.request(method, f"/api/v1/settings/paypal{path}").status_code == 401


def test_a_token_that_runs_out_early(client: TestClient, pretend: PretendPayPal, price: Any) -> None:
    p = price()
    pretend.expired = True
    assert "sandbox.paypal.com" in set_out(client, p)


def test_what_paypal_cant_sell(
    client: TestClient, auth: dict[str, str], pretend: PretendPayPal, price: Any
) -> None:  # fmt: skip
    for n, extra in enumerate([{"kind": "recurring", "interval": "month"}, {"kind": "plan", "payments": 3}, {"currency": "XPF"}, {"currency": "HUF", "amount": 4950}]):  # fmt: skip
        p = price(f"Thing {n}", **extra)
        assert "can't be bought just yet" in client.get(f"/my/buy/{p['slug']}").text
        r = client.post(f"/my/buy/{p['slug']}", data={"price": p["id"], "pay": "paypal"}, follow_redirects=False)
        assert r.status_code == 503
    for n, (extra, value) in enumerate([({"currency": "JPY", "amount": 4900}, "4900"), ({"currency": "HUF", "amount": 490000}, "4900"), ({"amount": 1999}, "19.99")]):  # fmt: skip
        out = set_out(client, price(f"Other {n}", **extra))
        assert pretend.orders[out.rpartition("token=")[2]]["purchase_units"][0]["amount"]["value"] == value


def test_terms_must_be_agreed_to(client: TestClient, auth: dict[str, str], pretend: PretendPayPal, price: Any) -> None:
    client.patch("/api/v1/settings/stripe", json={"ask_terms": True}, headers=auth)
    p = price()
    assert "I agree to the" in client.get("/my/buy/handbook").text
    r = client.post("/my/buy/handbook", data={"price": p["id"], "pay": "paypal"}, follow_redirects=False)
    assert r.status_code == 422
    set_out(client, p, agree="yes")


def test_money() -> None:
    for amount, currency in ((4900, "AUD"), (1, "AUD"), (105, "EUR"), (4900, "JPY"), (490000, "HUF")):
        sent = {"currency_code": currency, "value": paypal.figure(amount, currency)}
        assert paypal.cents(sent) == (amount, currency)
