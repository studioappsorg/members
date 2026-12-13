"""0.9 to 0.11: courses, live sessions, the dashboard and certificates."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from studioapps.members import access, sessions
from studioapps.members.config import Settings

from .conftest import account_db, give, outbox, sign_in
from .test_content import made, unlock, upload


class Course:
    def __init__(
        self, client: TestClient, auth: dict[str, str], product: Any, pacing: str = "open", **extra: Any
    ) -> None:
        self.client, self.auth = client, auth
        self.product = product("Academy", type="membership")
        self.settings = {"title": "Foundations", "pacing": pacing, "published": True, **extra}
        self.id = self.post("/programmes", self.settings)["id"]
        self.lessons: list[dict[str, Any]] = []
        for m in range(1, 4):
            module = self.post(f"/programmes/{self.id}/modules", {"title": f"Module {m}"})["modules"][-1]
            for n in range(1, 3):
                lesson = self.post(f"/modules/{module['id']}/lessons", {"title": f"Lesson {m}.{n}"})
                self.lessons.append(
                    self.post(f"/lessons/{lesson['id']}/steps", {"kind": "read", "body": f"About {m}.{n}"})
                )
        unlock(client, auth, self.product, ("programme", self.id))

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return made(self.client.post(f"/api/v1{path}", json=body, headers=self.auth))

    def put(self, path: str, body: dict[str, Any]) -> None:
        assert self.client.put(f"/api/v1{path}", json=body, headers=self.auth).status_code in (200, 204)

    def status(self, n: int) -> int:
        return self.client.get(f"/my/lesson/{self.lessons[n]['id']}").status_code

    def finish(self, n: int, csrf: str) -> Any:
        lesson = self.client.get(f"/api/v1/lessons/{self.lessons[n]['id']}", headers=self.auth).json()
        for step in lesson["steps"]:
            r = self.client.post(
                f"/my/lesson/{lesson['id']}/done/{step['id']}", data={"csrf": csrf}, follow_redirects=False
            )
            assert r.status_code == 303, r.text
        return r


@pytest.fixture
def course(client: TestClient, auth: dict[str, str], product: Any) -> Any:
    return lambda pacing="open", **extra: Course(client, auth, product, pacing, **extra)


# ---------------------------------------------------------------------------
# 0.9


def test_a_drip_course_opens_on_schedule(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course("drip", drip_days=7)
    give(client, auth, member(), c.product)
    sign_in(client, settings)
    assert [c.status(n) for n in range(6)] == [200, 200, 403, 403, 403, 403]
    assert "opens" in client.get(f"/my/course/{c.id}").text
    conn = account_db(settings)
    conn.execute("UPDATE grants SET starts_at = ?", (access.utc_in(days=-8),))
    assert [c.status(n) for n in range(6)] == [200, 200, 200, 200, 403, 403]


def test_a_sequential_course(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course("sequential")
    give(client, auth, member(), c.product)
    csrf = sign_in(client, settings)
    assert [c.status(n) for n in range(3)] == [200, 403, 403]
    r = c.finish(0, csrf)
    assert r.headers["location"] == f"/my/lesson/{c.lessons[1]['id']}"
    assert [c.status(n) for n in range(3)] == [200, 200, 403]
    # Nobody can tick a lesson that isn't open.
    step = client.get(f"/api/v1/lessons/{c.lessons[4]['id']}", headers=auth).json()["steps"][0]["id"]
    r = client.post(f"/my/lesson/{c.lessons[4]['id']}/done/{step}", data={"csrf": csrf})
    assert r.status_code == 403
    # Nor one by another lesson's door.
    assert client.post(f"/my/lesson/{c.lessons[0]['id']}/done/{step}", data={"csrf": csrf}).status_code == 404


def test_progress_survives_signing_out(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course()
    give(client, auth, member(), c.product)
    csrf = sign_in(client, settings)
    c.finish(0, csrf)
    c.status(3)  # opened, not finished
    client.post("/my/signout", data={"csrf": csrf})
    sign_in(client, settings)
    page = client.get("/my/").text
    assert "Continue where you left off" in page and "Module 2 · Lesson 2.2" in page and "1 of 6 lessons" in page
    staff = client.get(f"/api/v1/programmes/{c.id}/progress", headers=auth).json()["data"]
    assert staff[0]["done"] == 1 and staff[0]["of"] == 6 and staff[0]["at"] == "Module 1: Lesson 1.2"


def test_a_question_reaches_the_owner(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course()
    client.put("/api/v1/settings/portal", json={"support_email": "help@acme.example"}, headers=auth)
    give(client, auth, member(name="Sam"), c.product)
    csrf = sign_in(client, settings)
    url = f"/my/lesson/{c.lessons[0]['id']}"
    assert (
        "We&#39;ll reply by email" in (t := client.post(f"{url}/ask", data={"question": "Why?", "csrf": csrf}).text)
        or "reply by email" in t
    )
    email = outbox(settings)[-1]
    assert email["to"] == "help@acme.example" and email["reply_to"] == "sam@example.com" and "Why?" in email["text"]
    q = client.get("/api/v1/questions", headers=auth).json()["data"][0]
    client.patch(f"/api/v1/questions/{q['id']}", json={"answered": True}, headers=auth)
    assert client.get("/api/v1/questions", headers=auth).json()["data"] == []


def test_not_yours(client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any) -> None:
    c = course()
    member()
    sign_in(client, settings)
    assert c.status(0) == 404
    r = client.get(f"/my/course/{c.id}")
    assert r.status_code == 403 and "Included in Academy" in r.text


def test_a_preview_lesson(client: TestClient, auth: dict[str, str], course: Any) -> None:
    c = course()
    first, second = c.lessons[:2]
    c.put(f"/lessons/{first['id']}", {"title": "Lesson 1.1", "preview": True})
    page = client.get(f"/my/try/{first['id']}").text
    assert "About 1.1" in page and "Join Academy" in page
    assert client.get(f"/my/try/{second['id']}").status_code == 404
    c.put(f"/programmes/{c.id}", {**c.settings, "published": False})
    assert client.get(f"/my/try/{first['id']}").status_code == 404


def test_a_pdf_step_opens_with_its_lesson(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course("sequential")
    sheet = upload(client, auth, "sheet.pdf")
    c.post(f"/lessons/{c.lessons[1]['id']}/steps", {"kind": "pdf", "file_id": sheet["id"]})
    give(client, auth, member(), c.product)
    csrf = sign_in(client, settings)
    assert client.get(f"/my/download/{sheet['id']}").status_code == 403
    c.finish(0, csrf)
    assert client.get(f"/my/download/{sheet['id']}").status_code == 200


def test_steps_need_what_they_show(client: TestClient, auth: dict[str, str], course: Any) -> None:
    c = course()
    for bad in ({"kind": "video", "url": "https://evil.example"}, {"kind": "pdf"}, {"kind": "session"}):
        assert client.post(f"/api/v1/lessons/{c.lessons[0]['id']}/steps", json=bad, headers=auth).status_code == 422


# ---------------------------------------------------------------------------
# 0.10


def in_perth(**delta: float) -> datetime:
    return datetime.now(ZoneInfo("Australia/Perth")) + timedelta(**delta)


@pytest.fixture
def series(client: TestClient, auth: dict[str, str], product: Any) -> Any:
    def make(at: datetime, **extra: Any) -> Any:
        p = product("The Circle", type="membership")
        body = {
            "title": "Evening class",
            "starts": at.strftime("%Y-%m-%dT%H:%M"),
            "join_url": "https://zoom.us/j/secret",
            **extra,
        }
        s = made(client.post("/api/v1/series", json=body, headers=auth))
        unlock(client, auth, p, ("series", s["id"]))
        return s | {"product": p}

    return make


def test_repeats() -> None:
    assert sessions.slots("2027-01-31T19:00", "monthly", "2027-04-30") == [
        "2027-01-31T19:00", "2027-02-28T19:00", "2027-03-31T19:00", "2027-04-30T19:00"]  # fmt: skip
    assert len(sessions.slots("2027-01-01T19:00", "weekly", "2027-01-29")) == 5
    assert len(sessions.slots("2027-01-01T19:00", "fortnightly", "2027-01-29")) == 3
    assert len(sessions.slots("2027-01-01T19:00", "weekly", "2099-01-01")) == sessions.MOST


def test_seven_o_clock_stays_seven_when_the_clocks_change() -> None:
    before, after = (sessions.to_utc(f"2027-0{m}-01T19:00", "Australia/Sydney") for m in (4, 5))
    assert (before.hour, after.hour) == (8, 9)


def test_each_member_sees_their_own_time(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, series: Any
) -> None:
    s = series(datetime(2036, 6, 5, 9, 0))  # 9 am in Perth
    for email, zone, shown in (
        ("sam@example.com", "Australia/Perth", "9:00 am AWST"),
        ("pat@example.com", "America/New_York", "Wed 4 Jun, 9:00 pm EDT"),
    ):
        give(client, auth, member(email), s["product"])
        client.cookies.clear()
        sign_in(client, settings, email, tz=zone)
        page = client.get("/my/sessions").text
        assert shown in page and "zoom.us" not in page


def test_the_way_in_opens_fifteen_minutes_before(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, series: Any
) -> None:
    s = series(in_perth(minutes=30))
    o = s["occurrences"][0]["id"]
    sam = member()
    give(client, auth, sam, s["product"])
    sign_in(client, settings)
    assert client.get(f"/my/join/{o}", follow_redirects=False).status_code == 403
    conn = account_db(settings)

    def starts(minutes: int) -> Any:
        conn.execute(
            "UPDATE occurrences SET starts_at = ?, ends_at = ?",
            (access.utc_in(minutes=minutes), access.utc_in(minutes=minutes + 60)),
        )
        return client.get(f"/my/join/{o}", follow_redirects=False)

    assert starts(16).status_code == 403
    r = starts(14)
    assert r.status_code == 303 and r.headers["location"] == "https://zoom.us/j/secret"
    page = client.get("/my/").text
    assert "Join now" in page and "zoom.us" not in page
    assert starts(-59).status_code == 303
    assert starts(-61).status_code == 403
    # Not for someone without it.
    starts(5)
    member("pat@example.com")
    client.cookies.clear()
    sign_in(client, settings, "pat@example.com")
    assert client.get(f"/my/join/{o}", follow_redirects=False).status_code == 404


def test_reminders(client: TestClient, settings: Settings, auth: dict[str, str], member: Any, series: Any) -> None:
    s = series(in_perth(hours=23))
    give(client, auth, member(), s["product"])
    member("pat@example.com")  # hasn't got it
    sessions.run(settings)
    sessions.run(settings)
    assert [m["to"] for m in outbox(settings)] == ["sam@example.com"]
    assert "AWST" in outbox(settings)[0]["text"] and "zoom.us" not in outbox(settings)[0]["text"]
    conn = account_db(settings)
    conn.execute("UPDATE occurrences SET starts_at = ?", (access.utc_in(minutes=50),))
    sessions.run(settings)
    sessions.run(settings)
    assert len(outbox(settings)) == 2 and "within the hour" in outbox(settings)[1]["text"]


def test_cancelling_one_tells_people(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, series: Any
) -> None:
    first = in_perth(days=2)
    s = series(first, repeats="weekly", until=(first.date() + timedelta(days=21)).isoformat())
    assert len(s["occurrences"]) == 4
    give(client, auth, member(), s["product"])
    second = s["occurrences"][1]["id"]
    client.patch(f"/api/v1/occurrences/{second}", json={"cancelled": True}, headers=auth)
    assert outbox(settings)[-1]["subject"].startswith("Cancelled: Evening class")
    # Changing the series leaves that one cancelled.
    body = {k: s[k] for k in ("title", "starts", "repeats", "until", "join_url")} | {"minutes": 90}
    changed = made(client.put(f"/api/v1/series/{s['id']}", json=body, headers=auth))
    assert [o["cancelled"] for o in changed["occurrences"]] == [False, True, False, False]
    sign_in(client, settings)
    assert client.get("/my/sessions").text.count("<h3>Evening class") == 3


def test_the_calendar_feed(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, series: Any
) -> None:
    s = series(datetime(2036, 6, 5, 9, 0), title="Class; with, odd\\marks " + "é" * 60)
    sam = member()
    give(client, auth, sam, s["product"])
    sign_in(client, settings)
    import re

    found = re.search(r'value="http://localhost:8080(/my/calendar/[^"]+)"', client.get("/my/sessions").text)
    assert found
    client.cookies.clear()  # a calendar app isn't signed in
    r = client.get(found.group(1))
    assert r.headers["content-type"].startswith("text/calendar")
    assert "DTSTART:20360605T010000Z" in r.text and "zoom.us" not in r.text
    assert all(len(line.encode()) <= 75 for line in r.text.split("\r\n"))
    assert "Class\\; with\\, odd\\\\marks" in r.text.replace("\r\n ", "")
    # Once their access ends, so do the entries.
    client.patch(f"/api/v1/members/{sam['id']}/access/{s['product']['id']}", json={"remove": True}, headers=auth)
    assert "VEVENT" not in client.get(found.group(1)).text
    assert client.get("/my/calendar/wrong.ics").status_code == 404
    assert client.get("/my/calendar/.ics").status_code == 404


def test_recordings_on_vimeo(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, series: Any
) -> None:
    s = series(in_perth(days=-1))
    o = s["occurrences"][0]["id"]
    bad = client.patch(f"/api/v1/occurrences/{o}", json={"recording_url": "https://evil.example/v"}, headers=auth)
    assert bad.status_code == 422
    made(client.patch(f"/api/v1/occurrences/{o}", json={"recording_url": "https://vimeo.com/77/abc"}, headers=auth))
    give(client, auth, member(), s["product"])
    sign_in(client, settings)
    assert "Watch" in client.get("/my/sessions").text
    r = client.get(f"/my/recording/{o}")
    assert "https://player.vimeo.com/video/77?h=abc" in r.text
    assert "player.vimeo.com" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"  # Vimeo checks the site
    member("pat@example.com")
    client.cookies.clear()
    sign_in(client, settings, "pat@example.com")
    assert client.get(f"/my/recording/{o}").status_code == 404


def test_a_session_in_a_lesson(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course()
    body = {"title": "Q&A", "starts": in_perth(minutes=5).strftime("%Y-%m-%dT%H:%M"), "join_url": "https://zoom.us/j/1"}
    s = made(client.post("/api/v1/series", json=body, headers=auth))
    c.post(f"/lessons/{c.lessons[0]['id']}/steps", {"kind": "session", "series_id": s["id"]})
    give(client, auth, member(), c.product)
    sign_in(client, settings)
    step = client.get(f"/api/v1/lessons/{c.lessons[0]['id']}", headers=auth).json()["steps"][1]["id"]
    assert "Join now" in client.get(f"/my/lesson/{c.lessons[0]['id']}?step={step}").text
    assert client.get(f"/my/join/{s['occurrences'][0]['id']}", follow_redirects=False).status_code == 303
    client.delete(f"/api/v1/series/{s['id']}", headers=auth)
    assert c.status(0) == 200


def test_attendance(client: TestClient, auth: dict[str, str], member: Any, series: Any) -> None:
    s, sam = series(in_perth(days=-1)), member()
    give(client, auth, sam, s["product"])
    url = f"/api/v1/occurrences/{s['occurrences'][0]['id']}/attendance"
    assert client.put(url, json={"member_ids": [sam["id"]]}, headers=auth).status_code == 204
    assert client.get(url, headers=auth).json()["data"] == [{"id": sam["id"], "name": "sam@example.com", "came": True}]


# ---------------------------------------------------------------------------
# 0.11


def test_the_dashboard_shows_only_what_applies(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any, course: Any, series: Any
) -> None:
    sam = member(name="Sam Lee")
    sign_in(client, settings)
    page = client.get("/my/").text
    assert "Welcome, Sam" in page and "Nothing here yet" in page
    for title in ("Your courses", "Next session", "What's new", "Your library", "Your membership"):
        assert title not in page
    c, s, book = course(), series(in_perth(days=1)), product("Handbook")
    for p in (c.product, s["product"], book):
        give(client, auth, sam, p)
    page = client.get("/my/").text
    assert all(
        t in page for t in ("Your courses", "Next session", "Your library", "Evening class", "Handbook", "Foundations")
    )
    # The owner puts the library first and drops the courses.
    client.put(
        "/api/v1/settings/portal", json={"sections": ["library", "sessions"], "welcome": "Hi **there**"}, headers=auth
    )
    page = client.get("/my/").text
    assert (
        "Your courses" not in page
        and page.index("Your library") < page.index("Next session")
        and "<strong>there" in page
    )
    assert client.put("/api/v1/settings/portal", json={"sections": ["nonsense"]}, headers=auth).status_code == 422


def test_announcements(client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any) -> None:
    book, sam = product(), member()

    def announce(title: str, **extra: Any) -> Any:
        return made(client.post("/api/v1/announcements", json={"title": title, **extra}, headers=auth))

    one = announce("For everyone", body="Some *news* <img src=x onerror=alert(1)>")
    announce("For readers", products=[book["id"]])
    announce("For later", starts_on=(date.today() + timedelta(days=5)).isoformat())
    announce("Over", ends_on=(date.today() - timedelta(days=5)).isoformat())
    csrf = sign_in(client, settings)
    page = client.get("/my/").text
    assert "For everyone" in page and "<img src=x" not in page
    assert not any(t in page for t in ("For readers", "For later", "Over<"))
    give(client, auth, sam, book)
    assert "For readers" in client.get("/my/").text
    client.post(f"/my/news/{one['id']}/dismiss", data={"csrf": csrf})
    assert "For everyone" not in client.get("/my/").text


def test_a_certificate(client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any) -> None:
    c = course(certificate=True, cert_line="12 hours")
    c.put(f"/lessons/{c.lessons[5]['id']}", {"title": "Extra", "required": False})
    sam = member(name="Sam Lee")
    give(client, auth, sam, c.product)
    csrf = sign_in(client, settings)
    for n in range(4):
        c.finish(n, csrf)
    assert client.get("/api/v1/certificates", headers=auth).json()["data"] == []
    r = c.finish(4, csrf)  # the last one required
    page = client.get(r.headers["location"]).text
    assert "Congratulations!" in page and "Sam Lee" in page
    cert = client.get("/api/v1/certificates", headers=auth).json()["data"][0]["id"]
    assert outbox(settings)[-1]["subject"] == "Your certificate for Foundations"
    pdf = client.get(f"/my/certificate/{cert}/pdf")
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    assert "Certificate</a>" in client.get("/my/").text
    # Anyone can check it.
    cookies = dict(client.cookies)
    client.cookies.clear()
    page = client.get(f"/my/verify/{cert.lower()}").text
    assert "Valid" in page and "Sam Lee" in page and "12 hours" in page and "sam@example.com" not in page
    assert client.get("/my/verify/NOPE").status_code == 404
    assert client.get(f"/my/certificate/{cert}/pdf", follow_redirects=False).status_code == 303
    # The name can be put right once.
    client.cookies.update(cookies)
    sign_csrf = sign_in(client, settings)
    client.post(f"/my/certificate/{cert}/name", data={"name": "Samantha Łee", "csrf": sign_csrf})
    assert "Samantha Łee" in client.get(f"/my/verify/{cert}").text
    assert client.post(f"/my/certificate/{cert}/name", data={"name": "X", "csrf": sign_csrf}).status_code == 409
    assert client.get(f"/my/certificate/{cert}/pdf").status_code == 200
    # It stays after the course ends, and can be revoked.
    client.patch(f"/api/v1/members/{sam['id']}/access/{c.product['id']}", json={"remove": True}, headers=auth)
    assert client.get(f"/my/certificate/{cert}/pdf").status_code == 200
    assert "Your certificates" in client.get("/my/library").text
    client.patch(f"/api/v1/certificates/{cert}", json={"revoked": True, "reason": "refund"}, headers=auth)
    page = client.get(f"/my/verify/{cert}").text
    assert "Revoked" in page and "refund" not in page and "Samantha" not in page
    # Finishing again doesn't earn another.
    assert len(client.get("/api/v1/certificates", headers=auth).json()["data"]) == 1


def test_certificates_survive_their_course(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course(certificate=True)
    give(client, auth, member(), c.product)
    csrf = sign_in(client, settings)
    for n in range(6):
        c.finish(n, csrf)
    cert = client.get("/api/v1/certificates", headers=auth).json()["data"][0]["id"]
    assert client.delete(f"/api/v1/programmes/{c.id}", headers=auth).status_code == 204
    assert "Valid" in client.get(f"/my/verify/{cert}").text


def test_the_template(client: TestClient, auth: dict[str, str]) -> None:
    import io

    from PIL import Image

    picture = io.BytesIO()
    Image.new("RGB", (40, 20), "navy").save(picture, "PNG")
    logo = upload(client, auth, "logo.png", picture.getvalue(), picture=True)
    body = {"heading": "Diploma", "signer": "G. Melhuish", "logo_file": logo["id"], "signature_file": logo["id"]}
    made(client.put("/api/v1/settings/certificate", json=body, headers=auth))
    r = client.get("/api/v1/settings/certificate/sample", headers=auth)
    assert r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"


def test_no_certificate_unless_asked(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    c = course()
    give(client, auth, member(), c.product)
    csrf = sign_in(client, settings)
    for n in range(6):
        c.finish(n, csrf)
    assert client.get("/api/v1/certificates", headers=auth).json()["data"] == []
    assert "Completed" in client.get("/my/").text
    assert datetime.now(UTC)
