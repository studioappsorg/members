"""0.13: Groups. Members tells members their course has a group (Groups design §11.2): the buy
page, the email, a card on their home page, Your groups, and Discuss in the group on every lesson.
And Groups asks Members, through StudioHub, who's in a paid group and which lessons to link."""

from __future__ import annotations

import re
from typing import Any

from fastapi.testclient import TestClient

from studioapps.members.config import Settings

from .conftest import outbox, sign_in
from .hubkit import API, person, provision
from .hubkit import _fresh as _fresh
from .hubkit import app as app
from .hubkit import behind as behind
from .test_answers import ask
from .test_learning import course as course

GROUP = "https://studio.example.com/groups/g/foundations"


def test_members_are_told_about_the_group(
    client: TestClient, settings: Settings, auth: dict[str, str], course: Any
) -> None:
    c = course(group_url=GROUP)
    product = c.product
    made = client.post(f"/api/v1/products/{product['id']}/prices", json={"kind": "free"}, headers=auth)
    assert made.status_code == 201, made.text
    # The buy page.
    page = client.get(f"/my/buy/{product['slug']}").text
    assert "Includes a private group for Foundations" in page
    # The email with the way in.
    client.post(f"/my/buy/{product['slug']}", data={"price": made.json()["id"], "email": "sam@example.com"})
    mail = outbox(settings)[-1]
    assert "Foundations has a group" in mail["text"] and f"Join the group: {GROUP}" in mail["text"]
    # The home page: a card once, then Your groups.
    csrf = sign_in(client, settings, "sam@example.com")
    home = client.get("/my/").text
    assert "Your course has a group" in home and GROUP in home
    client.post(f"/my/group-card/{c.id}/hide", data={"csrf": csrf})
    home = client.get("/my/").text
    assert "Your course has a group" not in home and "Your groups" in home
    # Every lesson: Discuss in the group, or the lesson's own thread.
    first = c.lessons[0]["id"]
    assert f'href="{GROUP}">Discuss in the group' in client.get(f"/my/lesson/{first}").text
    thread = f"{GROUP}/posts/pst_1-lesson-one"
    lesson = client.get(f"/api/v1/lessons/{first}", headers=auth).json()
    r = client.put(f"/api/v1/lessons/{first}", json={"title": lesson["title"], "group_post_url": thread}, headers=auth)
    assert r.status_code == 200 and r.json()["group_post_url"] == thread
    assert f'href="{thread}">Discuss in the group' in client.get(f"/my/lesson/{first}").text


def test_a_course_without_a_group_says_nothing(
    client: TestClient, settings: Settings, auth: dict[str, str], course: Any
) -> None:
    c = course()
    made = client.post(f"/api/v1/products/{c.product['id']}/prices", json={"kind": "free"}, headers=auth).json()
    assert "private group" not in client.get(f"/my/buy/{c.product['slug']}").text
    client.post(f"/my/buy/{c.product['slug']}", data={"price": made["id"], "email": "sam@example.com"})
    assert "group" not in outbox(settings)[-1]["text"]
    sign_in(client, settings, "sam@example.com")
    assert "Your groups" not in client.get("/my/").text
    assert "Discuss in the group" not in client.get(f"/my/lesson/{c.lessons[0]['id']}").text


def test_groups_asks_who_has_access_and_for_lessons(app: TestClient, behind: Settings) -> None:
    provision(app)
    owner = person()
    product = app.post(f"{API}/products", json={"name": "Foundations", "status": "live"}, headers=owner).json()
    sam = app.post(f"{API}/members", json={"email": "sam@example.com"}, headers=owner).json()
    app.post(f"{API}/members/{sam['id']}/access", json={"product_id": product["id"]}, headers=owner)
    yes = ask(app, "access.check", {"email": "Sam@Example.com", "product": product["slug"]}, caller="groups")
    assert yes.json() == {"has_access": True}
    no = ask(app, "access.check", {"email": "ann@example.com", "product": product["id"]}, caller="groups")
    assert no.json() == {"has_access": False}
    assert ask(app, "access.check", {"email": "sam@example.com", "product": "nope"}, caller="groups").status_code == 422
    # Only Groups asks these; Bookings can't.
    assert ask(app, "access.check", {"email": "sam@example.com", "product": product["id"]}).status_code == 403

    programme = app.post(f"{API}/programmes", json={"title": "Foundations", "published": True}, headers=owner).json()
    module = app.post(f"{API}/programmes/{programme['id']}/modules", json={"title": "Start"}, headers=owner).json()
    lesson = app.post(f"{API}/modules/{module['modules'][-1]['id']}/lessons", json={"title": "Breathing"},
                      headers=owner).json()  # fmt: skip
    found = ask(app, "lessons.find", {"q": "breath"}, caller="groups").json()["lessons"]
    assert [(x["title"], x["course"]) for x in found] == [("Breathing", "Foundations")]
    assert re.search(rf"/my/lesson/{lesson['id']}$", found[0]["url"])
    # The course settings' list of groups is empty while Groups can't be asked.
    assert app.get(f"{API}/programmes/groups", headers=owner).json() == {"data": [], "hub": True}
