"""The Demo module's sample business (demo.py): Swan River Yoga's packs, downloads and members.

`tests/demo/members-demo.json` is Demo's document for Members, made with
`studio-demo build --app members --now 2026-12-12T07:30:00Z` (studioappsorg/demo). Make it again
when the format or the sample business changes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from studioapps.members import tenancy
from studioapps.members.config import Settings
from studioapps.members.db import connect

from .hubkit import API, IDS, person, provision, signed, visitor
from .hubkit import _fresh as _fresh
from .hubkit import app as app
from .hubkit import behind as behind

DOC: dict[str, Any] = json.loads((Path(__file__).parent / "demo" / "members-demo.json").read_text())
LOAD = "/_studio/accounts/acme/demo/load"


def body(**changes: Any) -> dict[str, Any]:
    return {**DOC, "business": {"name": "Swan River Yoga", "currency": "AUD"}, "people": {}, "refs": {},
            "replace": False, **changes}  # fmt: skip


def count(behind: Settings, sql: str, *args: Any) -> int:
    conn = connect(tenancy.place(behind, IDS["acme"]).database_path)
    try:
        return int(conn.execute(sql, args).fetchone()[0])
    finally:
        conn.close()


def test_loads_packs_downloads_and_members(app: TestClient, behind: Settings) -> None:
    provision(app)
    assert app.get("/_studio/manifest").json()["demo"] == {"format": 1}
    assert app.get("/_studio/accounts/acme/demo", headers=signed()).json() == {"empty": True, "format": 1}
    r = app.post(LOAD, json=body(), headers=signed())
    assert r.status_code == 200, r.text
    result = r.json()
    records = DOC["records"]
    assert result["counts"]["members"] == len(records["members"])
    assert result["counts"]["orders"] == len(records["orders"])
    assert result["counts"]["files"] == 2 and result["warnings"] == []
    assert app.get("/_studio/accounts/acme/demo", headers=signed()).json()["empty"] is False
    # Nothing was emailed or reported.
    assert count(behind, "SELECT COUNT(*) FROM mail_queue") == 0
    assert count(behind, "SELECT COUNT(*) FROM hub_events") == 0
    # The staff see the products and members like any others.
    products = app.get(f"{API}/products", headers=person()).json()["data"]
    assert {p["name"] for p in products} >= {"10-class pack", "Intro pack"}


def test_sarah_signs_in_with_the_published_code_and_has_her_downloads(app: TestClient, behind: Settings) -> None:
    provision(app)
    app.post(LOAD, json=body(), headers=signed()).raise_for_status()
    sarah = "member@swanriveryoga.example"
    app.post("/members/my/signin", data={"email": sarah}, headers=visitor())
    r = app.post("/members/my/code", data={"email": sarah, "code": "246810"}, headers=visitor(), follow_redirects=False)
    assert r.status_code == 303, r.text
    cookie = {"Cookie": r.headers["set-cookie"].split(";")[0]}
    assert app.get("/members/my/", headers={**visitor(), **cookie}).status_code == 200
    library = app.get("/members/my/library", headers={**visitor(), **cookie})
    assert "10-class pack" in library.text
    pack = app.get("/members/my/p/ten-pack", headers={**visitor(), **cookie})
    assert "Yoga Basics" in pack.text and "Pose Library" in pack.text
    conn = connect(tenancy.place(behind, IDS["acme"]).database_path)
    file_id = conn.execute("SELECT id FROM files WHERE title = 'Pose Library'").fetchone()["id"]
    conn.close()
    pdf = app.get(f"/members/my/download/{file_id}", headers={**visitor(), **cookie})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_the_code_is_only_for_sample_members(app: TestClient) -> None:
    provision(app)
    app.post(LOAD, json=body(), headers=signed()).raise_for_status()
    app.post(f"{API}/members", json={"email": "real@example.com"}, headers=person()).raise_for_status()
    app.post("/members/my/signin", data={"email": "real@example.com"}, headers=visitor())
    r = app.post("/members/my/code", data={"email": "real@example.com", "code": "246810"}, headers=visitor(),
                 follow_redirects=False)  # fmt: skip
    assert r.status_code == 422


def test_the_downloads_close_when_the_pack_ends(app: TestClient, behind: Settings) -> None:
    provision(app)
    app.post(LOAD, json=body(), headers=signed()).raise_for_status()
    # Grace's pack ran out 12 days before the document's date; Sarah's is still going.
    from studioapps.members import access

    conn = connect(tenancy.place(behind, IDS["acme"]).database_path)
    try:
        ids = {r["email"]: r["id"] for r in conn.execute("SELECT id, email FROM members")}
        col = conn.execute("SELECT id FROM collections WHERE title = 'Yoga Basics'").fetchone()["id"]
        from studioapps.members import content

        assert not content.can_open(conn, ids["grace.chen@inbox.example"], "collection", col)
        assert access.live_products(conn, ids["member@swanriveryoga.example"])
        assert content.can_open(conn, ids["member@swanriveryoga.example"], "collection", col)
    finally:
        conn.close()


def test_only_into_an_empty_account_unless_replacing(app: TestClient, behind: Settings) -> None:
    provision(app)
    assert app.post(LOAD, json=body(), headers=signed()).status_code == 200
    assert app.post(LOAD, json=body(), headers=signed()).status_code == 409
    again = app.post(LOAD, json=body(replace=True), headers=signed())
    assert again.status_code == 200, again.text
    assert count(behind, "SELECT COUNT(*) FROM members") == len(DOC["records"]["members"])
    assert count(behind, "SELECT COUNT(*) FROM files") == 2
    assert app.post(LOAD, json=body()).status_code == 401
    assert app.post(LOAD, json=body(format=2, replace=True), headers=signed()).status_code == 422


def test_sets_what_the_business_sells_and_the_templates(app: TestClient, behind: Settings) -> None:
    provision(app)
    records = {**DOC["records"], "business_types": ["classes", "spaceships"],
               "products": [{**p, "template": "class_pack" if p["key"] != "pack-unlimited" else "unlimited"}
                            for p in DOC["records"]["products"]]}  # fmt: skip
    assert app.post(LOAD, json=body(records=records), headers=signed()).status_code == 200
    got = app.get(f"{API}/settings/business", headers=person()).json()
    assert got["types"] == ["classes"] and got["words"]["credits"] == "classes"
    templates = {p["name"]: p["template"] for p in app.get(f"{API}/products", headers=person()).json()["data"]}
    assert set(templates.values()) == {"class_pack", "unlimited"}


def test_packs_classes_and_the_bookings_that_used_them(app: TestClient, behind: Settings) -> None:
    from datetime import UTC, datetime, timedelta

    def z(days: float) -> str:
        return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    provision(app)
    records = {**DOC["records"]}
    records["products"] = [{**p, "credits": 10} if p["key"] == "pack-ten" else p for p in records["products"]]
    records["orders"] = [{"key": "order-x", "member": "daniel", "product": "pack-ten", "amount": 22000,
                          "paid_at": z(-20), "ends_at": z(70), "used": 4}]  # fmt: skip
    records["class_bookings"] = [
        {"member": "daniel", "order": "order-x", "ref": "demo-p1", "at": z(-2), "state": "used", "detail": "Yin"},
        {"member": "daniel", "order": "order-x", "ref": "demo-p2", "at": z(2), "state": "held", "detail": "Vinyasa"},
        {"member": "daniel", "order": "order-x", "ref": "demo-p3", "at": z(3), "state": "returned", "detail": "Power"},
        {"member": "nobody", "order": "order-x", "ref": "demo-p4", "at": z(3), "state": "held"},
    ]
    r = app.post(LOAD, json=body(records=records), headers=signed())
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["class_bookings"] == 3 and any("demo-p4" in w for w in r.json()["warnings"])
    email = next(m["email"] for m in DOC["records"]["members"] if m["key"] == "daniel")
    (daniel,) = [m for m in app.get(f"{API}/members?q={email}", headers=person()).json()["data"] if m["email"] == email]
    got = app.get(f"{API}/members/{daniel['id']}/credits", headers=person()).json()
    (line,) = got["balance"]
    assert line["available"] == 6 and line["held"] == 1  # 10, less 2 earlier, 1 used, 1 booked
    assert any(h["detail"] == "Classes before these weeks" for h in got["history"])
