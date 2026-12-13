"""0.8: Bookings asking Members about members' classes, through StudioHub."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from studioapps.members.config import Settings

from .hubkit import API, person, provision, signed
from .hubkit import _fresh as _fresh
from .hubkit import app as app
from .hubkit import behind as behind

ASK = "/_studio/accounts/acme/answers"


def soon(days: float = 1) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def ask(app: TestClient, name: str, body: dict[str, Any], caller: str = "bookings") -> Any:
    return app.post(f"{ASK}/{name}", json=body, headers=signed(**{"from": caller}))


def setup(app: TestClient) -> dict[str, Any]:
    provision(app)
    owner = person()
    pack = app.post(f"{API}/products", json={"name": "5-class pack", "template": "class_pack", "credits": 5,
                                             "status": "live"}, headers=owner).json()  # fmt: skip
    app.post(f"{API}/products/{pack['id']}/prices", json={"kind": "one_off", "amount": 11500, "access_days": 60},
             headers=owner)  # fmt: skip
    sarah = app.post(f"{API}/members", json={"email": "sarah@example.com", "name": "Sarah"}, headers=owner).json()
    return {"pack": pack, "sarah": sarah, "owner": owner}


def test_bookings_holds_uses_and_returns_a_members_classes(app: TestClient, behind: Settings) -> None:
    s = setup(app)
    ends = (datetime.now(UTC) + timedelta(days=60)).date().isoformat()
    app.post(f"{API}/members/{s['sarah']['id']}/access", json={"product_id": s["pack"]["id"], "ends_on": ends},
             headers=s["owner"])  # fmt: skip
    got = ask(app, "credits.balance", {"email": "Sarah@Example.com"}).json()
    assert got["member"] is True and got["lines"][0]["count"] == 5

    r = ask(app, "credits.hold", {"email": "sarah@example.com", "ref": "bk_1", "at": soon(), "detail": "Vinyasa"})
    assert r.status_code == 200, r.text
    assert r.json()["held"] == 1 and r.json()["lines"][0]["count"] == 4
    assert ask(app, "credits.hold", {"email": "sarah@example.com", "ref": "bk_1", "at": soon()}).json()["held"] == 1
    assert ask(app, "credits.return", {"ref": "bk_1", "note": "Cancelled in time"}).json() == {"done": 1}
    assert ask(app, "credits.return", {"ref": "bk_1"}).json() == {"done": 0}
    ask(app, "credits.hold", {"email": "sarah@example.com", "ref": "bk_2", "at": soon()})
    assert ask(app, "credits.use", {"ref": "bk_2"}).json() == {"done": 1}
    history = app.get(f"{API}/members/{s['sarah']['id']}/credits", headers=s["owner"]).json()["history"]
    assert any(h["by"] == "Bookings" and h["detail"] == "Vinyasa" for h in history)


def test_no_pack_says_which_packs_would_do(app: TestClient, behind: Settings) -> None:
    setup(app)
    r = ask(app, "credits.hold", {"email": "sarah@example.com", "ref": "bk_1", "at": soon()})
    assert r.status_code == 409 and r.json()["type"].endswith("/no-credit")
    assert r.json()["member"] is True
    (pack,) = r.json()["packs"]
    assert pack["name"] == "5-class pack" and pack["credits"] == 5 and pack["price"]["amount"] == 11500
    assert pack["url"].endswith("/buy/5-class-pack")
    stranger = ask(app, "credits.hold", {"email": "new@example.com", "ref": "bk_2", "at": soon()})
    assert stranger.status_code == 409 and stranger.json()["member"] is False


def test_only_bookings_may_ask(app: TestClient, behind: Settings) -> None:
    setup(app)
    assert ask(app, "credits.balance", {"email": "sarah@example.com"}, caller="ledger").status_code == 403
    assert ask(app, "credits.drain", {}).status_code == 404
    assert app.post(f"{ASK}/credits.balance", json={"email": "sarah@example.com"}).status_code == 401
    assert ask(app, "credits.hold", {"email": "not an email", "ref": "x", "at": soon()}).status_code == 422
    assert {a["name"] for a in app.get("/_studio/manifest").json()["answers"]} >= {"credits.hold", "credits.use"}
