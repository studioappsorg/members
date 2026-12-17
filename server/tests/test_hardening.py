"""1.0: links aren't logged, forms can't be forged, pages are locked down."""

from __future__ import annotations

import logging
from typing import Any

from fastapi.testclient import TestClient

from studioapps.members.cli import _Redact
from studioapps.members.config import Settings

from .conftest import sign_in


def test_links_are_not_logged() -> None:
    for path in ("/my/link/SECRET", "/members/my/f/SECRET", "/a/acc_1/my/calendar/SECRET.ics", "/my/view/SECRET?x=1"):
        record = logging.LogRecord(
            "uvicorn.access", 20, "", 1, '%s - "%s %s HTTP/%s" %d', ("ip", "GET", path, "1.1", 200), None
        )
        _Redact().filter(record)
        assert "SECRET" not in record.getMessage()
    record = logging.LogRecord("uvicorn.access", 20, "", 1, "%s %s", ("GET", "/my/library"), None)
    _Redact().filter(record)
    assert "/my/library" in record.getMessage()


def test_every_change_needs_the_form_token(client: TestClient, settings: Settings, member: Any) -> None:
    member()
    sign_in(client, settings)
    for path in (
        "account",
        "billing",
        "news/x/dismiss",
        "lesson/x/done/y",
        "lesson/x/ask",
        "certificate/x/name",
        "report/x/again",
        "tz",
        "look",
    ):
        for token in ("", "wrong", "ключ"):
            assert client.post(f"/my/{path}", data={"csrf": token, "name": "X"}).status_code == 403, path
    assert client.get("/my/account").status_code == 200


def test_every_private_page_asks_for_sign_in(client: TestClient, member: Any) -> None:
    member()
    for path in ("", "library", "account", "sessions", "my-data", "p/x", "read/x", "download/x", "course/x", "lesson/x", "join/x",
                 "recording/x", "session/x.ics", "certificate/x", "certificate/x/pdf"):  # fmt: skip
        r = client.get(f"/my/{path}", follow_redirects=False)
        assert r.status_code == 303 and "/my/signin" in r.headers["location"], path


def test_pages_are_locked_down(client: TestClient, member: Any) -> None:
    member()
    h = client.get("/my/signin").headers
    assert (
        "script-src 'self';" in h["content-security-policy"]
        and "frame-ancestors 'self'" in h["content-security-policy"]
    )
    assert h["x-content-type-options"] == "nosniff" and h["cache-control"] == "no-store"
    r = client.get("/my/nothing-here")
    assert r.status_code == 404


def test_staff_api_is_closed(client: TestClient) -> None:
    """Every staff address but the few for signing in refuses a stranger."""
    from starlette.routing import Route

    open_ones = {
        "/api/v1/health",
        "/api/v1/auth/status",
        "/api/v1/auth/setup",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
    }
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    assert len(paths) > 80 and Route
    for path, methods in paths.items():
        if path in open_ones:
            continue
        for method in methods:
            r = client.request(method, path.replace("{", "").replace("}", ""), json={})
            assert r.status_code in (401, 422) and (r.status_code == 401 or "auth" in path or method != "get"), (
                method,
                path,
                r.status_code,
            )
