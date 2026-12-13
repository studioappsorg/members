"""0.7: credits. Packs and memberships give them; bookings hold, use and return them."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from studioapps.members import access, credits
from studioapps.members.config import Settings
from studioapps.members.db import connect, transaction

from .conftest import default_account


@pytest.fixture
def db(settings: Settings, client: TestClient) -> Iterator[sqlite3.Connection]:
    conn = connect(default_account(settings).database_path)
    yield conn
    conn.close()


def days(n: float) -> str:
    return access.iso(datetime.now(UTC) + timedelta(days=n))


def give(client: TestClient, auth: dict[str, str], member_id: str, product_id: str, ends_on: str | None = None) -> None:
    body = {"product_id": product_id, **({"ends_on": ends_on} if ends_on else {})}
    r = client.post(f"/api/v1/members/{member_id}/access", json=body, headers=auth)
    assert r.status_code in (200, 201), r.text


def line(client: TestClient, auth: dict[str, str], member_id: str, kind: str = "class") -> dict[str, Any]:
    got = client.get(f"/api/v1/members/{member_id}/credits", headers=auth).json()["balance"]
    return next((k for k in got if k["kind"] == kind), {"available": 0, "held": 0, "unlimited": False})


def test_templates_give_credits(client: TestClient, auth: dict[str, str]) -> None:
    pack = client.post(
        "/api/v1/products", json={"name": "10-class pack", "template": "class_pack"}, headers=auth
    ).json()
    assert pack["credits"] == 10 and pack["credits_unlimited"] is False and pack["credit_kind"] == "class"
    unl = client.post("/api/v1/products", json={"name": "Unlimited", "template": "unlimited"}, headers=auth).json()
    assert unl["credits"] is None and unl["credits_unlimited"] is True
    five = client.post(
        "/api/v1/products", json={"name": "5", "template": "class_pack", "credits": 5}, headers=auth
    ).json()
    assert five["credits"] == 5
    book = client.post("/api/v1/products", json={"name": "Book"}, headers=auth).json()
    assert book["credits"] is None and book["credits_unlimited"] is False
    r = client.patch(f"/api/v1/products/{five['id']}", json={"credits": 0}, headers=auth)
    assert r.json()["credits"] is None


def test_a_pack_gives_credits_that_bookings_hold_use_and_return(
    client: TestClient, auth: dict[str, str], member: Callable[..., dict[str, Any]], db: sqlite3.Connection
) -> None:
    pack = client.post("/api/v1/products", json={"name": "5-class pack", "template": "class_pack", "credits": 5},
                       headers=auth).json()  # fmt: skip
    sarah = member()
    ends = (datetime.now(UTC) + timedelta(days=60)).date().isoformat()
    give(client, auth, sarah["id"], pack["id"], ends)
    k = line(client, auth, sarah["id"])
    assert k["available"] == 5 and k["held"] == 0 and k["next_expiry"][:10] == ends
    assert client.get(f"/api/v1/members/{sarah['id']}", headers=auth).json()["credits"][0]["available"] == 5

    with transaction(db):
        credits.hold(db, sarah["id"], "class", "booking-1", at=days(1), detail="Vinyasa, Thursday")
        credits.hold(db, sarah["id"], "class", "booking-1", at=days(1))  # again: nothing more
        credits.hold(db, sarah["id"], "class", "booking-2", at=days(2))
    k = line(client, auth, sarah["id"])
    assert k["available"] == 3 and k["held"] == 2

    with transaction(db):
        assert credits.give_back(db, "booking-1", "Cancelled in time") == 1
        assert credits.use(db, "booking-2") == 1
        assert credits.use(db, "booking-2") == 0
    k = line(client, auth, sarah["id"])
    assert k["available"] == 4 and k["held"] == 0

    # Staff let a late cancel off.
    r = client.post(f"/api/v1/members/{sarah['id']}/credits/restore", json={"ref": "booking-2", "note": "Sick"},
                    headers=auth)  # fmt: skip
    assert r.status_code == 200, r.text
    assert line(client, auth, sarah["id"])["available"] == 5
    again = client.post(f"/api/v1/members/{sarah['id']}/credits/restore", json={"ref": "booking-2", "note": "x"},
                        headers=auth)  # fmt: skip
    assert again.status_code == 409

    history = client.get(f"/api/v1/members/{sarah['id']}/credits", headers=auth).json()["history"]
    actions = [h["action"] for h in history]
    assert actions.count("held") == 2 and "used" in actions and "returned" in actions and "restored" in actions
    assert any(h["detail"] == "Vinyasa, Thursday" for h in history)


def test_not_enough_credits_and_ones_that_end_before_the_class(
    client: TestClient, auth: dict[str, str], member: Callable[..., dict[str, Any]], db: sqlite3.Connection
) -> None:
    pack = client.post("/api/v1/products", json={"name": "Intro", "template": "intro_offer"}, headers=auth).json()
    sam = member()
    give(client, auth, sam["id"], pack["id"], (datetime.now(UTC) + timedelta(days=3)).date().isoformat())
    with transaction(db), pytest.raises(credits.NoCredit):
        credits.hold(db, sam["id"], "class", "late", at=days(10))  # the pack has ended by then
    with transaction(db), pytest.raises(credits.NoCredit):
        credits.hold(db, sam["id"], "class", "four", count=4, at=days(1))
    with transaction(db):
        credits.hold(db, sam["id"], "class", "three", count=3, at=days(1))
    assert line(client, auth, sam["id"])["available"] == 0
    with transaction(db), pytest.raises(credits.NoCredit):
        credits.hold(db, sam["id"], "class", "one-more", at=days(1))
    with transaction(db), pytest.raises(credits.NoCredit):
        credits.hold(db, sam["id"], "workshop", "other-kind", at=days(1))


def test_soonest_ending_credits_are_used_first(
    client: TestClient, auth: dict[str, str], member: Callable[..., dict[str, Any]], db: sqlite3.Connection
) -> None:
    sam = member()
    r = client.post(f"/api/v1/members/{sam['id']}/credits",
                    json={"change": 2, "note": "Welcome back", "until": (datetime.now(UTC) + timedelta(days=5)).date().isoformat()},
                    headers=auth)  # fmt: skip
    assert r.status_code == 200, r.text
    client.post(f"/api/v1/members/{sam['id']}/credits", json={"change": 3, "note": "Gift"}, headers=auth)
    k = line(client, auth, sam["id"])
    assert k["available"] == 5 and k["expiring"] == 2
    with transaction(db):
        credits.hold(db, sam["id"], "class", "b", count=2, at=days(1))
    k = line(client, auth, sam["id"])
    assert k["available"] == 3 and k["next_expiry"] is None
    taken = client.post(f"/api/v1/members/{sam['id']}/credits", json={"change": -4, "note": "Oops"}, headers=auth)
    assert taken.status_code == 409
    client.post(f"/api/v1/members/{sam['id']}/credits", json={"change": -1, "note": "Oops"}, headers=auth)
    assert line(client, auth, sam["id"])["available"] == 2


def test_unlimited_counts_nothing_and_removing_the_purchase_removes_the_credits(
    client: TestClient, auth: dict[str, str], member: Callable[..., dict[str, Any]], db: sqlite3.Connection
) -> None:
    unl = client.post("/api/v1/products", json={"name": "Unlimited", "template": "unlimited"}, headers=auth).json()
    jo = member("jo@example.com")
    give(client, auth, jo["id"], unl["id"], (datetime.now(UTC) + timedelta(days=30)).date().isoformat())
    with transaction(db):
        for n in range(12):
            credits.hold(db, jo["id"], "class", f"u{n}", at=days(1))
    k = line(client, auth, jo["id"])
    assert k["unlimited"] is True and k["held"] == 12
    r = client.patch(f"/api/v1/members/{jo['id']}/access/{unl['id']}", json={"remove": True, "note": "Refund"},
                     headers=auth)  # fmt: skip
    assert r.status_code == 200, r.text
    assert line(client, auth, jo["id"])["unlimited"] is False
    with transaction(db), pytest.raises(credits.NoCredit):
        credits.hold(db, jo["id"], "class", "after", at=days(1))


def test_each_paid_month_gives_that_months_credits(
    client: TestClient, auth: dict[str, str], member: Callable[..., dict[str, Any]], db: sqlite3.Connection
) -> None:
    eight = client.post(
        "/api/v1/products", json={"name": "8 a month", "template": "class_membership"}, headers=auth
    ).json()
    kim = member("kim@example.com")
    give(client, auth, kim["id"], eight["id"], (datetime.now(UTC) + timedelta(days=30)).date().isoformat())
    with transaction(db):
        credits.hold(db, kim["id"], "class", "m1", count=3, at=days(1))
        credits.use(db, "m1")
    assert line(client, auth, kim["id"])["available"] == 5
    grant = db.execute("SELECT id FROM grants WHERE member_id = ?", (kim["id"],)).fetchone()["id"]
    with transaction(db):  # next month is paid: the 5 left end, 8 new begin
        start = access.iso(datetime.now(UTC) - timedelta(seconds=1))
        credits.for_period(db, grant, start, days(30))
        credits.for_period(db, grant, start, days(30))  # Stripe telling us twice
    assert line(client, auth, kim["id"])["available"] == 8


def test_members_see_their_classes(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Callable[..., dict[str, Any]],
    db: sqlite3.Connection,
) -> None:  # fmt: skip
    from .conftest import sign_in

    pack = client.post("/api/v1/products", json={"name": "10-class pack", "template": "class_pack", "status": "live"},
                       headers=auth).json()  # fmt: skip
    sam = member()
    give(client, auth, sam["id"], pack["id"], "2099-02-14")
    with transaction(db):
        credits.hold(db, sam["id"], "class", "b1", at=days(1))
    sign_in(client, settings)
    for page in ("/my/", "/my/library"):
        text = client.get(page).text
        assert "<strong>9</strong> classes left" in text and "Use by" in text and "1 booked" in text, page
