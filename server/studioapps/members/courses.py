"""Courses: a programme has modules, modules have lessons, and lessons have steps.

A lesson is complete when every step in it is ticked. Which lessons are open depends on the course:

    open         all of them
    drip         the first module straight away, then another every so many days after joining
    sequential   each lesson once those before it are complete

A course with certificates on gives one when every lesson marked required is complete.
"""

from __future__ import annotations

import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from . import access, content, events, mailout
from .db import now

CERT_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


@dataclass
class Lesson:
    row: sqlite3.Row
    module: str
    steps: list[sqlite3.Row]
    done: set[str] = field(default_factory=set)
    opens_at: str | None = None
    """When it will open by itself; None when it's open, or when it waits for another lesson."""
    open: bool = True

    @property
    def id(self) -> str:
        return str(self.row["id"])

    @property
    def title(self) -> str:
        return str(self.row["title"])

    @property
    def complete(self) -> bool:
        return all(s["id"] in self.done for s in self.steps)

    @property
    def next_step(self) -> sqlite3.Row:
        return next((s for s in self.steps if s["id"] not in self.done), self.steps[0])


@dataclass
class Course:
    row: sqlite3.Row
    modules: list[tuple[str, list[Lesson]]]

    @property
    def lessons(self) -> list[Lesson]:
        return [x for _, lessons in self.modules for x in lessons]

    @property
    def done(self) -> int:
        return sum(x.complete for x in self.lessons)

    @property
    def percent(self) -> int:
        return round(100 * self.done / len(self.lessons)) if self.lessons else 0

    @property
    def complete(self) -> bool:
        """Every required lesson (or every lesson, if none is)."""
        needed = [x for x in self.lessons if x.row["required"]] or self.lessons
        return bool(needed) and all(x.complete for x in needed)

    @property
    def next(self) -> Lesson | None:
        return next((x for x in self.lessons if x.open and not x.complete), None)

    def lesson(self, lesson_id: str) -> Lesson | None:
        return next((x for x in self.lessons if x.id == lesson_id), None)


def began(conn: sqlite3.Connection, member_id: str, programme_id: str) -> str | None:
    """When they first had the course, through something they still have."""
    ids = list(content.unlocking(conn, "programme", programme_id) & access.live_products(conn, member_id))
    if not ids:
        return None
    marks = ",".join("?" * len(ids))
    start: str = conn.execute(
        f"SELECT MIN(starts_at) FROM grants WHERE member_id = ? AND removed_at IS NULL AND product_id IN ({marks})",
        (member_id, *ids),
    ).fetchone()[0]
    return start


def load(conn: sqlite3.Connection, programme_id: str, member_id: str | None = None) -> Course | None:
    """The course as this member finds it; None if it isn't theirs. With no member, all of it."""
    row = conn.execute("SELECT * FROM programmes WHERE id = ?", (programme_id,)).fetchone()
    if row is None:
        return None
    start = None
    if member_id is not None:
        start = began(conn, member_id, programme_id)
        if start is None or not row["published"]:
            return None
    done = {r[0] for r in conn.execute("SELECT step_id FROM step_done WHERE member_id = ?", (member_id or "",))}
    modules: list[tuple[str, list[Lesson]]] = []
    blocked = False
    for m in conn.execute(
        "SELECT * FROM modules WHERE programme_id = ? ORDER BY position, id", (programme_id,)
    ).fetchall():
        lessons = []
        for r in conn.execute("SELECT * FROM lessons WHERE module_id = ? ORDER BY position, id", (m["id"],)).fetchall():
            steps = conn.execute("SELECT * FROM steps WHERE lesson_id = ? ORDER BY position, id", (r["id"],)).fetchall()
            if not steps:
                continue  # still being written
            lesson = Lesson(r, m["title"], steps, done & {s["id"] for s in steps})
            if start is not None and row["pacing"] == "drip":
                at = access.iso(datetime.fromisoformat(start) + timedelta(days=len(modules) * row["drip_days"]))
                if at > now():
                    lesson.open, lesson.opens_at = False, at
            elif start is not None and row["pacing"] == "sequential":
                lesson.open = not blocked
                blocked = blocked or not lesson.complete
            lessons.append(lesson)
        if lessons:
            modules.append((m["title"], lessons))
    return Course(row, modules)


def mine(conn: sqlite3.Connection, member_id: str) -> list[Course]:
    """Every course a member has, the ones they've used last first, finished ones at the end."""
    products = access.live_products(conn, member_id)
    ids = {r["target_id"] for r in conn.execute("SELECT product_id, target_id FROM unlocks WHERE kind = 'programme'")
           if r["product_id"] in products}  # fmt: skip
    seen = {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT m.programme_id, MAX(s.at) FROM lesson_seen s JOIN lessons l ON l.id = s.lesson_id"
            " JOIN modules m ON m.id = l.module_id WHERE s.member_id = ? GROUP BY m.programme_id",
            (member_id,),
        )
    }
    found = [c for c in (load(conn, i, member_id) for i in ids) if c is not None and c.lessons]
    found.sort(key=lambda c: seen.get(c.row["id"], ""), reverse=True)
    found.sort(key=lambda c: c.complete)
    return found


def for_lesson(conn: sqlite3.Connection, lesson_id: str) -> str | None:
    row = conn.execute(
        "SELECT m.programme_id FROM lessons l JOIN modules m ON m.id = l.module_id WHERE l.id = ?", (lesson_id,)
    ).fetchone()
    return str(row[0]) if row else None


def resume(conn: sqlite3.Connection, member_id: str, found: list[Course]) -> tuple[Course, Lesson] | None:
    """Where they left off: the last lesson they opened that isn't finished, or else what's next."""
    for r in conn.execute("SELECT lesson_id FROM lesson_seen WHERE member_id = ? ORDER BY at DESC", (member_id,)):
        for c in found:
            lesson = c.lesson(r["lesson_id"])
            if lesson is not None and lesson.open and not lesson.complete:
                return c, lesson
    for c in found:
        if c.next is not None and not c.complete:
            return c, c.next
    return None


def tick(conn: sqlite3.Connection, member: sqlite3.Row, step_id: str, business: str, url: str) -> str | None:
    """Call inside a transaction. Mark a step done. Returns a certificate's id, if that earned one."""
    row = conn.execute("SELECT lesson_id FROM steps WHERE id = ?", (step_id,)).fetchone()
    programme_id = for_lesson(conn, row["lesson_id"])
    assert programme_id is not None
    was = load(conn, programme_id, member["id"])
    conn.execute("INSERT OR IGNORE INTO step_done VALUES (?, ?, ?)", (member["id"], step_id, now()))
    course = load(conn, programme_id, member["id"])
    if course is None or not course.complete or was is None or was.complete:
        return None
    cert = award(conn, member, course.row, business, url) if course.row["certificate"] else None
    data = {
        "person": events.person(conn, member["id"]), "course": {"id": programme_id, "title": course.row["title"]},
        "certificate_url": f"{url}/certificate/{cert}" if cert else "",
    }  # fmt: skip
    events.emit(conn, "course.completed", data, f"/members/{member['id']}")
    return cert


def award(conn: sqlite3.Connection, member: sqlite3.Row, programme: sqlite3.Row, business: str, url: str) -> str:
    row = conn.execute(
        "SELECT id FROM certificates WHERE member_id = ? AND programme_id = ?", (member["id"], programme["id"])
    ).fetchone()
    if row is not None:
        return str(row["id"])
    cert_id = "-".join("".join(secrets.choice(CERT_ALPHABET) for _ in range(5)) for _ in range(3))
    name = member["name"] or member["email"].partition("@")[0]
    conn.execute(
        "INSERT INTO certificates (id, member_id, programme_id, name, course, extra, issued_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (cert_id, member["id"], programme["id"], name, programme["title"], programme["cert_line"], now()),
    )
    mailout.queue(
        conn, member["email"], f"Your certificate for {programme['title']}",
        f"Congratulations, {name}!\n\nYou've completed {programme['title']}. Download your certificate here:\n"
        f"{url}/certificate/{cert_id}\n\n{business}\n",
    )  # fmt: skip
    return cert_id


def outline(conn: sqlite3.Connection, programme_id: str) -> list[dict[str, Any]]:
    """For staff: everything in a course, written or not."""
    out = []
    for m in conn.execute(
        "SELECT * FROM modules WHERE programme_id = ? ORDER BY position, id", (programme_id,)
    ).fetchall():
        lessons = conn.execute(
            "SELECT l.*, (SELECT COUNT(*) FROM steps s WHERE s.lesson_id = l.id) AS steps FROM lessons l"
            " WHERE module_id = ? ORDER BY position, id",
            (m["id"],),
        )
        out.append({"id": m["id"], "title": m["title"], "lessons": [
            {**dict(x), "required": bool(x["required"]), "preview": bool(x["preview"])} for x in lessons]})  # fmt: skip
    return out


# ---------------------------------------------------------------------------
# Groups: telling members a course has a group (Groups design §11.2)


def groups_of_product(conn: sqlite3.Connection, product_id: str) -> list[dict[str, str]]:
    """The groups of the published courses a product opens: [{"course", "url"}]."""
    rows = conn.execute(
        "SELECT p.title, p.group_url FROM unlocks u JOIN programmes p ON p.id = u.target_id"
        " WHERE u.product_id = ? AND u.kind = 'programme' AND p.published = 1 AND p.group_url != ''"
        " ORDER BY u.position",
        (product_id,),
    ).fetchall()
    return [{"course": r["title"], "url": r["group_url"]} for r in rows]


def groups_words(conn: sqlite3.Connection, product_id: str) -> str:
    """For the email after someone gets a product: each course's group, with its link."""
    found = groups_of_product(conn, product_id)
    if not found:
        return ""
    lines = [f"{g['course']} has a group, where you can talk with everyone on the course.\nJoin the group: {g['url']}"
             for g in found]  # fmt: skip
    return "\n\n".join(lines)


def my_groups(conn: sqlite3.Connection, member_id: str, found: list[Course]) -> tuple[list[Course], list[Course]]:
    """(every course of theirs with a group, those whose "Your course has a group" card they haven't hidden)."""
    with_group = [c for c in found if c.row["group_url"]]
    hidden = {r[0] for r in conn.execute("SELECT programme_id FROM group_cards WHERE member_id = ?", (member_id,))}
    return with_group, [c for c in with_group if c.row["id"] not in hidden]
