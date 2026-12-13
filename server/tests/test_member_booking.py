"""0.8: members book classes in the member area. Members holds the class from their pack, and
asks Bookings (through the hub) for the timetable and the place."""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from studioapps.members import access, hubanswers, tenancy
from studioapps.members.accounts import token_hash
from studioapps.members.config import Settings
from studioapps.members.db import connect, transaction

from .hubkit import API, IDS, person, provision, visitor
from .hubkit import _fresh as _fresh
from .hubkit import app as app
from .hubkit import behind as behind

START = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class Bookings:
    def __init__(self) -> None:
        self.places: dict[str, dict[str, Any]] = {}
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.full = False
        self.late = False
        self.waiting: dict[str, Any] | None = None

    def session(self, booked: str | None = None) -> dict[str, Any]:
        return {"id": "ses_1", "title": "Vinyasa", "start_utc": START, "end_utc": START, "with": "Priya",
                "room": "Main studio", "places_left": 0 if self.full else 4, "full": self.full, "open": True,
                "needs_credit": True, "credit_kind": "class", "credit_cost": 1, "booking_id": booked,
                "description": "", "detail": "Vinyasa, Thu 18 Dec 9:30 am", "cutoff_minutes": 120, "waitlist": True,
                "waiting": self.waiting}  # fmt: skip

    def __call__(self, settings: Settings, account: str, app: str, name: str, body: dict[str, Any]) -> dict[str, Any]:
        assert account == "acme" and app == "bookings"
        self.asked.append((name, body))
        booked = next(iter(self.places), None)
        if name == "classes.session":
            return self.session(booked)
        if name == "classes.upcoming":
            return {"days": {START[:10]: [self.session(booked)]}, "cutoff_minutes": 120}
        if name == "classes.mine":
            waiting = (
                [
                    {
                        **self.waiting,
                        "title": "Vinyasa",
                        "start_utc": START,
                        "session_id": "ses_1",
                        "needs_credit": True,
                        "credit_kind": "class",
                        "credit_cost": 1,
                        "detail": "Vinyasa",
                    }
                ]
                if self.waiting
                else []
            )
            return {"places": [{"booking_id": b, "title": "Vinyasa", "start_utc": START, "with": "Priya", "room": "",
                                "credit": "held", "late": self.late} for b in self.places], "waiting": waiting}  # fmt: skip
        if name == "classes.wait":
            self.waiting = {"id": "wlt_1", "status": "waiting", "position": 1, "offer_until": None}
            return self.waiting
        if name == "classes.accept":
            assert self.waiting and self.waiting["status"] == "offered"
            self.places["bk_2"] = body
            self.waiting = None
            return {"booking_id": "bk_2"}
        if name in ("classes.leave", "classes.decline"):
            self.waiting = None
            return {"status": "ok"}
        if name == "classes.book":
            if self.full:
                raise hubanswers.AskError(409, {"title": "This session is full"})
            self.places["bk_1"] = body
            return {"booking_id": "bk_1"}
        if name == "classes.cancel":
            place = self.places.pop(body["booking_id"])
            return {"booking_id": "bk_1", "late": self.late, "credit": "use" if self.late else "return",
                    "credit_ref": place["credit_ref"]}  # fmt: skip
        raise AssertionError(name)


@pytest.fixture
def bookings(monkeypatch: pytest.MonkeyPatch) -> Bookings:
    found = Bookings()
    monkeypatch.setattr(hubanswers, "ask", found)
    return found


def signed_in(app: TestClient, behind: Settings, email: str = "sarah@example.com") -> dict[str, str]:
    conn = connect(tenancy.place(behind, IDS["acme"]).database_path)
    token, csrf = secrets.token_urlsafe(32), "csrf-token"
    with transaction(conn):
        member = conn.execute("SELECT id FROM members WHERE email = ?", (email,)).fetchone()["id"]
        conn.execute("INSERT INTO member_sessions (token_hash, member_id, csrf, viewer, expires_at) VALUES (?, ?, ?, '', ?)",
                     (token_hash(token), member, csrf, access.iso(datetime.now(UTC) + timedelta(days=1))))  # fmt: skip
    conn.close()
    return {**visitor(), "Cookie": f"mb_member={token}"}


def studio(app: TestClient, classes: int = 2) -> dict[str, Any]:
    provision(app)
    owner = person()
    app.put(f"{API}/settings/business", json={"types": ["classes"]}, headers=owner)
    pack = app.post(f"{API}/products", json={"name": "5-class pack", "template": "class_pack", "credits": 5,
                                             "status": "live"}, headers=owner).json()  # fmt: skip
    app.post(f"{API}/products/{pack['id']}/prices", json={"kind": "one_off", "amount": 11500, "access_days": 60},
             headers=owner)  # fmt: skip
    sarah = app.post(f"{API}/members", json={"email": "sarah@example.com", "name": "Sarah Lee"}, headers=owner).json()
    if classes:
        app.post(f"{API}/members/{sarah['id']}/credits", json={"change": classes, "note": "Welcome"}, headers=owner)
    return {"sarah": sarah, "owner": owner}


def left(app: TestClient, made: dict[str, Any]) -> int:
    got = app.get(f"{API}/members/{made['sarah']['id']}/credits", headers=made["owner"]).json()["balance"]
    return int(got[0]["available"]) if got else 0


def test_a_member_books_with_a_class_and_cancels_in_time(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    made = studio(app)
    me = signed_in(app, behind)
    home = app.get("/members/my/", headers=me).text
    assert 'href="/members/my/book"' in home
    page = app.get("/members/my/book", headers=me).text
    assert "Vinyasa" in page and "/members/my/book/ses_1" in page and "<strong>2</strong> classes left" in page
    one = app.get("/members/my/book/ses_1", headers=me).text
    assert "Uses 1 class from your pack · 2 left" in one and "Book this class" in one
    r = app.post("/members/my/book/ses_1", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/book?booked=bk_1")
    ref = bookings.places["bk_1"]["credit_ref"]
    assert ref.startswith("mbk_") and left(app, made) == 1
    listed = app.get("/members/my/book", headers=me).text
    assert "Your bookings" in listed and "Free to cancel until 2 hours before" in listed
    gone = app.post("/members/my/bookings/bk_1/cancel", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False)
    assert gone.headers["location"].endswith("cancelled=yes") and left(app, made) == 2


def test_a_late_cancel_uses_the_class(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    made = studio(app)
    me = signed_in(app, behind)
    app.post("/members/my/book/ses_1", data={"csrf": "csrf-token"}, headers=me)
    bookings.late = True
    gone = app.post("/members/my/bookings/bk_1/cancel", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False)
    assert gone.headers["location"].endswith("cancelled=late") and left(app, made) == 1
    history = app.get(f"{API}/members/{made['sarah']['id']}/credits", headers=made["owner"]).json()["history"]
    assert [h["action"] for h in history][:2] == ["used", "held"]


def test_no_classes_shows_the_packs(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    studio(app, classes=0)
    me = signed_in(app, behind)
    one = app.get("/members/my/book/ses_1", headers=me).text
    assert "You need a pack or membership to book this" in one and "5-class pack" in one and "/buy/5-class-pack" in one
    r = app.post("/members/my/book/ses_1", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False)
    assert r.headers["location"].endswith("/book/ses_1") and not bookings.places


def test_a_full_class_gives_the_class_back(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    made = studio(app)
    me = signed_in(app, behind)
    bookings.full = False
    real = bookings.__call__

    def full_on_book(settings: Settings, account: str, app_: str, name: str, body: dict[str, Any]) -> dict[str, Any]:
        if name == "classes.book":
            raise hubanswers.AskError(409, {"title": "This session is full"})
        return real(settings, account, app_, name, body)

    hubanswers.ask = full_on_book  # type: ignore[assignment]  (monkeypatched back by the fixture)
    r = app.post("/members/my/book/ses_1", data={"csrf": "csrf-token"}, headers=me)
    assert "This session is full. Nothing was taken from your pack." in r.text
    assert left(app, made) == 2


def test_without_bookings_the_member_area_says_so(
    app: TestClient, behind: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    studio(app)

    def no_bookings(*_: Any) -> dict[str, Any]:
        raise hubanswers.AskError(
            404,
            {
                "title": "There's no bookings app here",
                "instance": "/_hub/api/apps/members/accounts/acme/ask/bookings/x",
            },
        )

    monkeypatch.setattr(hubanswers, "ask", no_bookings)
    me = signed_in(app, behind)
    assert "Booking isn't open here yet" in app.get("/members/my/book", headers=me).text
    assert re.search(r"Booking isn.t open", app.get("/members/my/book/ses_1", headers=me).text)


def test_a_member_waits_and_takes_an_offered_place(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    made = studio(app)
    me = signed_in(app, behind)
    bookings.full = True
    page = app.get("/members/my/book", headers=me).text
    assert "Join waiting list" in page and "/members/my/wait/ses_1" in page
    joined = app.post("/members/my/wait/ses_1", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False)
    assert joined.headers["location"].endswith("waiting=yes")
    page = app.get("/members/my/book", headers=me).text
    assert "Waiting lists" in page and "number 1 in line" in page and "Waiting · number 1" in page
    # A place comes free and is offered to her.
    assert bookings.waiting is not None
    bookings.waiting = {**bookings.waiting, "status": "offered", "offer_until": START}
    page = app.get("/members/my/book", headers=me).text
    assert "A place is yours: Vinyasa" in page and "Take the place" in page
    took = app.post("/members/my/waiting/wlt_1/accept", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False)
    assert took.headers["location"].endswith("booked=bk_2")
    assert bookings.places["bk_2"]["credit_ref"].startswith("mbk_") and left(app, made) == 1


def test_letting_an_offer_go(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    studio(app)
    me = signed_in(app, behind)
    bookings.waiting = {"id": "wlt_1", "status": "offered", "position": None, "offer_until": START}
    gone = app.post(
        "/members/my/waiting/wlt_1/decline", data={"csrf": "csrf-token"}, headers=me, follow_redirects=False
    )
    assert gone.headers["location"].endswith("waiting=declined") and bookings.waiting is None


def test_a_class_studios_home_and_tabs(app: TestClient, behind: Settings, bookings: Bookings) -> None:
    studio(app)
    me = signed_in(app, behind)
    app.post("/members/my/book/ses_1", data={"csrf": "csrf-token"}, headers=me)
    home = app.get("/members/my/", headers=me).text
    assert "Your next class" in home and "Vinyasa" in home and "with Priya" in home
    assert "<strong>1</strong> class left" in home and 'class="ticks"' in home
    assert "Free to cancel until 2 hours before" in home
    tabs = re.findall(r'<nav class="tabs".*?</nav>', home, re.S)[0]
    assert [t for t in re.findall(r"<span>(\w+)</span>", tabs)] == ["Home", "Book", "Library", "Account"]
    assert 'href="/members/my/" aria-current="page"' in tabs
    book = app.get("/members/my/book", headers=me).text
    assert 'href="/members/my/book" aria-current="page"' in book


def test_the_member_area_installs_as_an_app(app: TestClient, behind: Settings) -> None:
    studio(app)
    me = signed_in(app, behind)
    page = app.get("/members/my/", headers=me).text
    assert '<link rel="manifest" href="/members/my/manifest.webmanifest">' in page
    made = app.get("/members/my/manifest.webmanifest", headers=visitor()).json()
    assert made["start_url"] == "/members/my/" and made["scope"] == "/members/my/" and made["display"] == "standalone"
    assert made["theme_color"].startswith("#") and {i["sizes"] for i in made["icons"]} == {"any", "192x192", "512x512"}
    png = app.get("/members/my/icon-192.png", headers=visitor())
    assert png.headers["content-type"] == "image/png" and png.content.startswith(b"\x89PNG")
    assert app.get("/members/my/icon-77.png", headers=visitor()).status_code == 404
    assert "<svg" in app.get("/members/my/icon.svg", headers=visitor()).text
    worker = app.get("/members/my/sw.js", headers=visitor())
    assert worker.headers["content-type"].startswith("text/javascript") and "caches.open" in worker.text
    assert "You're offline" in app.get("/members/my/offline", headers=visitor()).text


def test_a_shop_for_what_they_dont_have(app: TestClient, behind: Settings) -> None:
    made = studio(app)
    app.put(f"{API}/settings/business", json={"types": ["digital"]}, headers=made["owner"])
    me = signed_in(app, behind)
    home = app.get("/members/my/", headers=me).text
    assert "You might like" in home and "5-class pack" in home and "/members/my/buy/5-class-pack" in home
    tabs = re.findall(r'<nav class="tabs".*?</nav>', home, re.S)[0]
    assert "Shop" in tabs and "Book" not in tabs
    shop = app.get("/members/my/shop", headers=me).text
    assert "5-class pack" in shop and "5 classes" in shop and "Get it" in shop
