"""0.6: what the business sells, product templates and the words they bring."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_business_types_start_unchosen(client: TestClient, auth: dict[str, str]) -> None:
    got = client.get("/api/v1/settings/business", headers=auth).json()
    assert got["types"] == [] and got["chosen"] is False
    assert got["words"]["credits"] == "credits"
    assert [t["key"] for t in got["choices"]] == ["classes", "digital", "courses", "community"]
    assert got["templates"][-1]["key"] == "other"
    assert not any(t["suggested"] for t in got["templates"])


def test_choosing_types_orders_templates_and_words(client: TestClient, auth: dict[str, str]) -> None:
    r = client.put("/api/v1/settings/business", json={"types": ["classes", "digital", "classes"]}, headers=auth)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["types"] == ["classes", "digital"]
    assert got["words"] == {"credit": "class", "credits": "classes", "library": "Library", "lead": "Book a class"}
    keys = [t["key"] for t in got["templates"]]
    assert keys[:4] == ["class_pack", "class_membership", "unlimited", "intro_offer"]
    assert keys[4:6] == ["download", "made_to_order"]
    assert [t["key"] for t in got["templates"] if t["suggested"]] == keys[:6]
    assert client.get("/api/v1/settings", headers=auth).json()["business"]["types"] == ["classes", "digital"]
    bad = client.put("/api/v1/settings/business", json={"types": ["bakery"]}, headers=auth)
    assert bad.status_code == 422


def test_a_product_remembers_its_template(client: TestClient, auth: dict[str, str]) -> None:
    pack = client.post("/api/v1/products", json={"name": "10-class pack", "template": "class_pack"}, headers=auth)
    assert pack.status_code == 201, pack.text
    assert pack.json()["template"] == "class_pack" and pack.json()["type"] == "membership"
    course = client.post("/api/v1/products", json={"name": "Bookkeeping", "template": "course"}, headers=auth).json()
    assert course["type"] == "bundle"
    blank = client.post("/api/v1/products", json={"name": "Thing", "template": "other"}, headers=auth).json()
    assert blank["template"] == "" and blank["type"] == "digital"
    own = client.post("/api/v1/products", json={"name": "Mine", "template": "download", "type": "bundle"}, headers=auth)
    assert own.json()["type"] == "bundle"
    nope = client.post("/api/v1/products", json={"name": "X", "template": "spaceship"}, headers=auth)
    assert nope.status_code == 422
