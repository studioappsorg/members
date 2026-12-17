"""0.14: each member's own look for the member area (Account > How it looks)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from studioapps.members.config import Settings
from studioapps.members.portal import looks

from .conftest import account_db, sign_in


def saved(settings: Settings) -> str:
    conn = account_db(settings)
    try:
        return str(conn.execute("SELECT look FROM members WHERE email = 'sam@example.com'").fetchone()["look"])
    finally:
        conn.close()


def test_the_account_page_offers_the_look(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    sign_in(client, settings)
    page = client.get("/my/account").text
    assert "How it looks" in page and 'name="mode" value="system" checked' in page
    assert 'data-look=""' in page and 'data-look-url="/my/look"' in page
    assert client.get("/my/static/look.js").status_code == 200


def test_a_look_from_the_page_script(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    csrf = sign_in(client, settings)
    r = client.post(
        "/my/look",
        data={"look": "dark.white.charcoal.2d9cdb.sz2k1c", "csrf": csrf},
        headers={"X-Requested-With": "fetch"},
    )
    assert r.status_code == 204
    assert saved(settings) == "dark.white.charcoal.2d9cdb.sz2k1c"
    page = client.get("/my/account").text
    assert 'data-look="dark.white.charcoal.2d9cdb.sz2k1c"' in page
    assert 'name="mode" value="dark" checked' in page and 'value="2d9cdb" aria-label="Sky" checked' in page


def test_a_look_from_the_plain_form(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    csrf = sign_in(client, settings)
    body = {"mode": "light", "light": "mist", "dark": "black", "accent": "custom", "custom": "#AB12CD", "csrf": csrf}
    r = client.post("/my/look", data=body, follow_redirects=False)
    assert r.status_code == 303 and "member_look=light.mist.black.ab12cd." in r.headers["set-cookie"]
    assert saved(settings).startswith("light.mist.black.ab12cd.")
    assert looks.chosen(saved(settings))["custom"] == "ab12cd"


def test_only_the_choices_on_offer(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    csrf = sign_in(client, settings)
    for bad in (
        "dark.white.charcoal.red.1",
        "neon.linen.navy.app.1",
        "dark.linen.navy.app",
        "x" * 40,
        "dark.linen.navy.app.1;x",
    ):
        r = client.post("/my/look", data={"look": bad, "csrf": csrf}, headers={"X-Requested-With": "fetch"})
        assert r.status_code == 422, bad
    assert client.post("/my/look", data={"look": "dark.linen.navy.app.1", "csrf": "wrong"}).status_code == 403
    assert saved(settings) == ""


def test_signed_out_no_look_is_kept() -> None:
    assert looks.chosen("") == {"mode": "system", "light": "linen", "dark": "navy", "accent": "app", "custom": ""}
    assert looks.valid("system.linen.navy.app.0") and not looks.valid("system.linen.navy.APP.0")
