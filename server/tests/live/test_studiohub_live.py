"""Members behind a real StudioHub and a real Caddy 2.10: the gateway signs people in and names
the account, the hub's job runner provisions the account and pushes people with signed calls, a
website's enquiry form and a script with an API key get through with nobody signed in, and forged
headers never arrive.

Needs a Python with StudioHub installed (STUDIOHUB_PYTHON, e.g. the venv of a studio_hub checkout's
server/) and a Caddy 2.10+ binary (MEMBERS_CADDY); skipped otherwise:

    STUDIOHUB_PYTHON=../studio_hub/.venv/bin/python MEMBERS_CADDY=$(which caddy) pytest tests/live

With PLAYWRIGHT_CHROMIUM (a Chromium or Chrome binary) it also opens Members in a browser.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

HUB_PYTHON = os.environ.get("STUDIOHUB_PYTHON", "")
CADDY = os.environ.get("MEMBERS_CADDY", "")
pytestmark = pytest.mark.skipif(not (HUB_PYTHON and CADDY), reason="needs STUDIOHUB_PYTHON and MEMBERS_CADDY")

WEB = Path(__file__).resolve().parents[3] / "web" / "dist"
OWNER = {
    "business_name": "Acme Clinic",
    "username": "acme-clinic",
    "name": "Ada Owner",
    "email": "ada@example.com",
    "password": "correct horse battery",
}
ORDER = {"number": "A42", "customer": {"email": "lee@example.com", "name": "Lee Chan", "phone": ""}}
SHOP = {
    "slug": "shop",
    "name": "Shop",
    "version": "1.0.0",
    "contract": 2,
    "roles": [{"id": "owner", "name": "Owner"}],
    "default_role": "owner",
    "events": [{"type": "order.placed", "example": ORDER}],
}
PAGE = {"Accept": "text/html"}
FORGED = {"X-Studio-User": "usr_FORGED", "X-Studio-Role": "owner", "X-Studio-Account": "someone-else"}
"""Headers a browser might send to pretend; Caddy drops them, and the hub sends the real ones."""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait(url: str) -> None:
    for _ in range(150):
        try:
            httpx.get(url, timeout=0.5)
            return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError(f"{url} never came up")


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    from studioapps.members.hub import MANIFEST

    tmp = tmp_path_factory.mktemp("live")
    hub_port, app_port, gate_port = _free_port(), _free_port(), _free_port()
    gate = f"http://127.0.0.1:{gate_port}"
    hub_env = {**os.environ, "STUDIOHUB_DATA_DIR": str(tmp / "hub"), "STUDIOHUB_BASE_URL": gate}
    hub_cli = [HUB_PYTHON, "-m", "studiohub.cli"]
    procs = [subprocess.Popen([*hub_cli, "serve", "--port", str(hub_port)], env=hub_env, stderr=subprocess.DEVNULL)]
    try:
        _wait(f"http://127.0.0.1:{hub_port}/_hub/health")
        httpx.post(f"http://127.0.0.1:{hub_port}/_hub/setup", json=OWNER).raise_for_status()
        manifest = tmp / "manifest.json"
        manifest.write_text(json.dumps(MANIFEST))
        credential = tmp / "credential"
        subprocess.run(
            [*hub_cli, "register-app", "--manifest", str(manifest), "--upstream", f"http://127.0.0.1:{app_port}",
             "--all", "--credential-file", str(credential)],
            env=hub_env, check=True, capture_output=True,
        )  # fmt: skip
        # Another app, which only reports events: what sets off an automation.
        shop = tmp / "shop.json"
        shop.write_text(json.dumps(SHOP))
        shop_credential = tmp / "shop-credential"
        subprocess.run(
            [*hub_cli, "register-app", "--manifest", str(shop), "--upstream", "http://127.0.0.1:9",
             "--all", "--credential-file", str(shop_credential)],
            env=hub_env, check=True, capture_output=True,
        )  # fmt: skip
        app_env = {
            **os.environ,
            "STUDIO_HUB": "on",
            "STUDIO_BASE_PATH": "/members",
            "STUDIO_GATEWAY_IPS": "127.0.0.1",
            "STUDIO_HUB_URL": f"http://127.0.0.1:{hub_port}",
            "STUDIO_APP_CREDENTIAL": credential.read_text().strip(),
            "MEMBERS_BASE_URL": f"{gate}/members",
            "MEMBERS_DATA_DIR": str(tmp / "hub" / "accounts"),
            "MEMBERS_WEB_DIR": str(WEB),
        }
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "studioapps.members.cli", "serve", "--port", str(app_port)],
                env=app_env,
                stderr=subprocess.DEVNULL,
            )
        )
        _wait(f"http://127.0.0.1:{app_port}/_studio/health")
        generated = subprocess.run(
            [*hub_cli, "caddyfile", "--site", f":{gate_port}", "--hub", f"127.0.0.1:{hub_port}"],
            env=hub_env, check=True, capture_output=True, text=True,
        ).stdout  # fmt: skip
        caddyfile = tmp / "Caddyfile"
        caddyfile.write_text("{\n\tadmin off\n}\n" + generated)
        procs.append(
            subprocess.Popen(
                [CADDY, "run", "--config", str(caddyfile), "--adapter", "caddyfile"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
        _wait(f"{gate}/_hub/health")
        yield {"gate": gate, "data": tmp / "hub" / "accounts", "app": f"http://127.0.0.1:{app_port}",
               "hub": f"http://127.0.0.1:{hub_port}", "shop": shop_credential.read_text().strip()}  # fmt: skip
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            proc.wait(timeout=10)


def _signed_in(gate: str) -> tuple[httpx.Client, str]:
    client = httpx.Client(base_url=gate, follow_redirects=False)
    response = client.post("/_hub/login", json={"email": OWNER["email"], "password": OWNER["password"]})
    response.raise_for_status()
    return client, str(response.json()["csrf_token"])


def _until(check: Any, what: str) -> None:
    for _ in range(100):
        if check():
            return
        time.sleep(0.1)
    raise AssertionError(what)


def test_the_hub_provisions_the_account(stack: dict[str, Any]) -> None:
    """The hub's job runner calls /_studio/…/provision, signed with its key: the account's
    database appears in its folder, and the logins database in the app's own."""
    database = stack["data"] / "acme-clinic" / "members" / "members.db"
    _until(database.exists, "the hub never provisioned the account")
    assert (stack["data"] / "_apps" / "members" / "members.db").is_file()


def test_signed_in_through_the_gateway(stack: dict[str, Any]) -> None:
    owner, csrf = _signed_in(stack["gate"])
    me = owner.get("/_hub/session").json()["user"]
    owner.put(f"/_hub/users/{me['id']}/apps/members", json={"role": "owner"},
              headers={"X-CSRF-Token": csrf}).raise_for_status()  # fmt: skip

    status = owner.get("/members/api/v1/auth/status", headers=FORGED).json()
    assert status["hub"] and not status["setup_required"]
    session = status["user"]
    assert session["user"]["email"] == OWNER["email"] and session["csrf_token"] == csrf
    assert session["account"]["role"] == "owner" and session["account"]["name"] == "acme-clinic"
    stack["account_id"] = session["account"]["id"]

    page = owner.get("/members/people", headers=PAGE)
    assert page.status_code == 200 and '<script src="/_hub/bar.js" defer></script>' in page.text
    assert page.headers["x-frame-options"] == "SAMEORIGIN"

    body = {"first_name": "Jane", "last_name": "Smith", "emails": [{"email": "jane@example.com"}]}
    assert owner.post("/members/api/v1/people", json=body).status_code == 403  # no security token
    made = owner.post("/members/api/v1/people", json=body, headers={"X-CSRF-Token": csrf})
    assert made.status_code == 201, made.text

    # For the hub's left panel, which keeps each app's items for two minutes: made before it asks.
    task = {"title": "Ring Jane", "due_date": "2020-01-01"}
    assert owner.post("/members/api/v1/tasks", json=task, headers={"X-CSRF-Token": csrf}).status_code == 201

    # Signing in and people are the hub's.
    refused = owner.post("/members/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert refused.status_code == 409


def test_the_website_and_scripts_get_through(stack: dict[str, Any]) -> None:
    owner, csrf = _signed_in(stack["gate"])
    account_id = owner.get("/members/api/v1/auth/status").json()["user"]["account"]["id"]
    enquiry = owner.get("/members/api/v1/settings/website").json()["enquiry_url"]
    assert enquiry == f"{stack['gate']}/members/a/{account_id}/public/enquiry"

    anon = httpx.Client(base_url=stack["gate"], follow_redirects=False)
    sent = anon.post(enquiry, json={"email": "cara@example.com", "name": "Cara Jones"}, headers=FORGED)
    assert sent.status_code == 200, sent.text

    key = owner.post(
        "/members/api/v1/api-keys", json={"name": "script", "scopes": ["read"]}, headers={"X-CSRF-Token": csrf}
    )
    assert key.status_code == 201, key.text
    found = anon.get("/members/api/v1/people", headers={"Authorization": f"Bearer {key.json()['token']}"})
    assert found.status_code == 200
    assert {p["first_name"] for p in found.json()["data"]} >= {"Jane", "Cara"}

    # The team's pages and API are not public.
    assert anon.get("/members/people", headers=PAGE).status_code == 302
    assert anon.get("/members/api/v1/people").status_code == 401


def test_the_hubs_own_calls_are_never_reachable_through_the_gateway(stack: dict[str, Any]) -> None:
    anon = httpx.Client(base_url=stack["gate"])
    assert anon.get("/members/_studio/manifest").status_code == 404


def test_home_figures(stack: dict[str, Any]) -> None:
    """StudioHub's Home asks for the account's figures with a signed call and shows them."""
    owner, _ = _signed_in(stack["gate"])

    def shown() -> bool:
        home = owner.get("/_hub/me/home").json()
        return "People" in json.dumps(home) and '"people"' in json.dumps(home)

    _until(shown, f"Members's figures never reached Home: {owner.get('/_hub/me/home').text[:500]}")


def test_the_business_name_comes_from_the_hub(stack: dict[str, Any]) -> None:
    """Set once in StudioHub's Business settings, it reaches Members and is read-only there."""
    owner, csrf = _signed_in(stack["gate"])
    change = {"X-CSRF-Token": csrf}
    owner.put(
        "/_hub/account/settings/profile", json={"business_name": "Acme Clinic"}, headers=change
    ).raise_for_status()
    owner.put("/_hub/account/settings/regional", json={"time_zone": "Australia/Sydney", "date_format": "dmy"},
              headers=change).raise_for_status()  # fmt: skip

    def arrived() -> bool:
        name = owner.get("/members/api/v1/auth/status").json()["user"]["account"]["name"]
        zone = owner.get("/members/api/v1/settings").json()["general"]["timezone"]
        return bool(name == "Acme Clinic" and zone == "Australia/Sydney")

    _until(arrived, "the hub's business settings never reached Members")
    refused = owner.patch("/members/api/v1/accounts/current", json={"name": "Mine"}, headers=change)
    assert refused.status_code == 409, refused.text


def test_the_hubs_activity(stack: dict[str, Any]) -> None:
    """The person added above is in the hub's activity feed."""
    owner, _ = _signed_in(stack["gate"])
    _until(
        lambda: "Jane Smith was added to Members" in owner.get("/_hub/me/home").text,
        f"Members's events never reached the hub: {owner.get('/_hub/me/home').text[:800]}",
    )


def test_search_and_needs_attention_in_the_hub(stack: dict[str, Any]) -> None:
    """The hub's search finds the person made above; its left panel shows an overdue task."""
    owner, _ = _signed_in(stack["gate"])
    found = owner.get("/_hub/me/search", params={"q": "Jane Smith"}).json()
    results = [r for g in found["groups"] if g["app"] == "members" for r in g["results"]]
    assert [r["title"] for r in results] == ["Jane Smith"], found
    assert results[0]["link"].startswith("/members/people/per_")

    _until(lambda: "1 overdue task" in owner.get("/_hub/me/attention").text, "Members's items never reached the hub")


def test_an_automation_adds_someone_once(stack: dict[str, Any]) -> None:
    """Another app's event → members.upsert → note.add, made and run by the real hub. The same
    event again changes nothing."""
    owner, csrf = _signed_in(stack["gate"])
    change = {"X-CSRF-Token": csrf}
    me = owner.get("/_hub/session").json()["user"]
    owner.put(f"/_hub/users/{me['id']}/apps/shop", json={"role": "owner"}, headers=change).raise_for_status()
    automation = {
        "name": "Website sale",
        "trigger": {"app": "shop", "event": "order.placed"},
        "steps": [
            {"name": "members", "app": "members", "action": "members.upsert",
             "input": {"email": "{{event.customer.email}}", "name": "{{event.customer.name}}",
                       "phone": "{{event.customer.phone}}", "tags": ["customer"]}},
            {"name": "note", "app": "members", "action": "note.add",
             "input": {"members_id": "{{steps.members.members_id}}", "text": "Ordered {{event.number}}"}},
        ],
    }  # fmt: skip
    made = owner.post("/_hub/automations", json=automation, headers=change)
    assert made.status_code == 201, made.text

    event = {"id": "ord_1", "type": "order.placed", "account": OWNER["username"], "data": ORDER}  # fmt: skip
    for _ in range(2):
        httpx.post(f"{stack['hub']}/_hub/api/apps/shop/events", json=event,
                   headers={"Authorization": f"Bearer {stack['shop']}"}).raise_for_status()  # fmt: skip

    def runs() -> Any:
        return owner.get("/_hub/automations/runs").json()["data"]

    _until(lambda: any(r["status"] == "done" for r in runs()), f"the run never finished: {runs()}")
    assert len(runs()) == 1
    people = owner.get("/members/api/v1/people", params={"q": "lee@example.com"}).json()["data"]
    assert [(p["name"], p["tags"]) for p in people] == [("Lee Chan", ["customer"])]
    timeline = owner.get(f"/members/api/v1/people/{people[0]['id']}/timeline").json()["data"]
    notes = [a for a in timeline if a["type"] == "note"]
    assert [(a["body"], a["user_name"]) for a in notes] == [("Ordered A42", "by automation: Website sale")]


@pytest.mark.skipif(not os.environ.get("PLAYWRIGHT_CHROMIUM"), reason="needs PLAYWRIGHT_CHROMIUM")
def test_in_a_browser(stack: dict[str, Any], tmp_path: Path) -> None:
    """Signed in through the hub, Members loads with StudioHub's bar and no Log out of its own;
    its links keep the base path. No script errors."""
    from playwright.sync_api import sync_playwright

    shots = Path(os.environ.get("MEMBERS_SHOTS", str(tmp_path)))
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ["PLAYWRIGHT_CHROMIUM"])
        errors: list[str] = []
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        signed = context.request.post(
            f"{stack['gate']}/_hub/login", data={"email": OWNER["email"], "password": OWNER["password"]}
        )
        assert signed.ok, signed.text()
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{stack['gate']}/members/people")
        page.wait_for_selector(".app-bar")
        page.wait_for_selector("#studiohub-bar")
        assert page.get_by_text("Log out").count() == 0  # the hub signs people out
        page.get_by_text("Jane Smith").first.click()
        page.wait_for_load_state("networkidle")
        assert page.url.startswith(f"{stack['gate']}/members/people/")  # in-app links keep the base path
        page.screenshot(path=str(shots / "hub-person.png"))
        page.goto(f"{stack['gate']}/members/users")
        page.wait_for_load_state("networkidle")
        assert page.get_by_text("Add someone").count() == 0  # people are added in StudioHub
        page.screenshot(path=str(shots / "hub-users.png"))
        page.goto(f"{stack['gate']}/members/settings")
        page.get_by_text("Change in StudioHub").first.wait_for()
        page.screenshot(path=str(shots / "hub-settings.png"), full_page=True)
        page.goto(f"{stack['gate']}/members/account")
        page.get_by_role("heading", name="Daily digest").wait_for()  # Members's own, so still here
        assert page.get_by_label("Current password").count() == 0  # the hub's
        page.screenshot(path=str(shots / "hub-your-email.png"))
        browser.close()
    assert errors == []
