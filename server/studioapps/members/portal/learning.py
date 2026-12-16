"""The member's dashboard, courses, live sessions and certificates."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Form
from fastapi.responses import RedirectResponse, Response

from .. import access, certificate, content, courses, credits, deliveries, events, mailout, sessions, storage
from ..db import now, transaction
from ..errors import ProblemError
from ..ids import new_id
from . import C, Csrf, booking, routes, staff_emails, throttled, visitor_ip


def announcements(conn: sqlite3.Connection, member_id: str) -> list[sqlite3.Row]:
    mine = access.live_products(conn, member_id)
    rows = conn.execute(
        "SELECT * FROM announcements a WHERE starts_at <= :now AND (ends_at IS NULL OR ends_at > :now) AND NOT EXISTS"
        " (SELECT 1 FROM dismissals d WHERE d.announcement_id = a.id AND d.member_id = :m) ORDER BY starts_at DESC",
        {"now": now(), "m": member_id},
    ).fetchall()
    return [r for r in rows if not (wanted := set(json.loads(r["products"]))) or wanted & mine]


@routes.get("/")
def dashboard(ctx: C) -> Response:
    member = ctx.need()
    found = courses.mine(ctx.conn, member["id"])
    soon = sessions.upcoming(ctx.conn, member["id"], 8)
    held = access.holdings(ctx.conn, member["id"])
    active = [h for h in held if h["state"] == "active"]
    certs = {r["programme_id"]: r["id"] for r in _certificates(ctx, member["id"])}
    in_course = {r[0] for r in ctx.conn.execute("SELECT DISTINCT product_id FROM unlocks WHERE kind = 'programme'")}
    groups, new_groups = courses.my_groups(ctx.conn, member["id"], found)
    return ctx.page(
        "dashboard.html",
        first=(member["name"] or "").split(" ")[0],
        resume=courses.resume(ctx.conn, member["id"], found),
        courses=found, certs=certs, soon=soon, can_join=sessions.can_join,
        news=announcements(ctx.conn, member["id"]),
        library=[h for h in active if h["product_id"] not in in_course][:4], more=len(active) > 4, anything=bool(active),
        memberships=[h for h in active if not h["permanent"]],
        credit_lines=credits.for_member(ctx.conn, member["id"]),
        problem=any(h.get("subscription") == "problem" for h in held),
        kind=ctx.kind, classes=booking.glance(ctx, member),
        arrived=_arrived(ctx, member["id"], active), suggestions=suggestions(ctx, member["id"]),
        groups=groups, new_groups=new_groups,
    )  # fmt: skip


def _arrived(ctx: C, member_id: str, active: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest thing they got in the last fortnight: a report made for them, or a purchase."""
    since = access.iso(datetime.now(UTC) - timedelta(days=14))
    report = next((d for d in deliveries.mine(ctx.conn, member_id) if d["created_at"] >= since and d["file_id"]
                   and not d["gone_at"]), None)  # fmt: skip
    if report is not None:
        return {"kind": "report", "title": f"Your {report['title']} is ready", "when": report["created_at"],
                "file_id": report["file_id"]}  # fmt: skip
    got = sorted((h for h in active if h["starts_at"] and h["starts_at"] >= since and h["type"] != "membership"),
                 key=lambda h: h["starts_at"], reverse=True)  # fmt: skip
    if got:
        return {"kind": "product", "title": got[0]["name"], "when": got[0]["starts_at"], "slug": got[0]["slug"],
                "summary": got[0]["summary"]}  # fmt: skip
    return None


def suggestions(ctx: C, member_id: str, limit: int = 4) -> list[dict[str, Any]]:
    """Things on sale they don't have, with their first price."""
    from ..api.products import price_view

    have = access.live_products(ctx.conn, member_id)
    out = []
    for p in ctx.conn.execute("SELECT * FROM products WHERE status = 'live' ORDER BY updated_at DESC"):
        if p["id"] in have:
            continue
        price = ctx.conn.execute(
            "SELECT * FROM prices WHERE product_id = ? AND active = 1 ORDER BY position, id LIMIT 1", (p["id"],)
        ).fetchone()
        if price is None:
            continue
        out.append({"name": p["name"], "slug": p["slug"], "summary": p["summary"], "image_url": p["image_url"],
                    "price": price_view(price), "credits": p["credits"], "unlimited": bool(p["credits_unlimited"])})  # fmt: skip
        if len(out) >= limit:
            break
    return out


@routes.get("/shop")
def shop(ctx: C) -> Response:
    member = ctx.need()
    return ctx.page("shop.html", items=suggestions(ctx, member["id"], limit=60))


@routes.post("/news/{announcement_id}/dismiss")
def dismiss(ctx: C, announcement_id: str, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    with transaction(ctx.conn):
        ctx.conn.execute(
            "INSERT OR IGNORE INTO dismissals SELECT ?, id FROM announcements WHERE id = ?",
            (member["id"], announcement_id),
        )
    return ctx.go("/")


@routes.post("/group-card/{programme_id}/hide")
def hide_group_card(ctx: C, programme_id: str, csrf: Csrf = "") -> Response:
    """The one-time "Your course has a group" card: hidden once they've seen it."""
    member = ctx.change(csrf)
    with transaction(ctx.conn):
        ctx.conn.execute(
            "INSERT OR IGNORE INTO group_cards SELECT ?, id FROM programmes WHERE id = ?", (member["id"], programme_id)
        )
    return ctx.go("/")


# ---------------------------------------------------------------------------
# Courses


@routes.get("/course/{programme_id}")
def course(ctx: C, programme_id: str) -> Response:
    member = ctx.need()
    found = courses.load(ctx.conn, programme_id, member["id"])
    if found is None:
        names = content.product_names(ctx.conn, content.unlocking(ctx.conn, "programme", programme_id))
        row = ctx.conn.execute(
            "SELECT title FROM programmes WHERE id = ? AND published = 1", (programme_id,)
        ).fetchone()
        if row is None:
            raise ProblemError(404, "not-found", "Course not found")
        return ctx.page("locked.html", 403, title=row["title"], within=names)
    cert = ctx.conn.execute(
        "SELECT id FROM certificates WHERE member_id = ? AND programme_id = ?", (member["id"], programme_id)
    ).fetchone()
    return ctx.page("course.html", course=found, cert=cert)


def _lesson(ctx: C, lesson_id: str) -> tuple[courses.Course, courses.Lesson]:
    member = ctx.need()
    programme_id = courses.for_lesson(ctx.conn, lesson_id)
    found = courses.load(ctx.conn, programme_id, member["id"]) if programme_id else None
    lesson = found.lesson(lesson_id) if found else None
    if found is None or lesson is None:
        raise ProblemError(404, "not-found", "Lesson not found", "It may not be part of something you have.")
    if not lesson.open:
        when = f"It opens on {ctx.day(lesson.opens_at)}." if lesson.opens_at else "Finish the lessons before it first."
        raise ProblemError(403, "not-open", "That lesson isn't open yet", when)
    return found, lesson


def _show(ctx: C, step: sqlite3.Row, signed_in: bool = True) -> dict[str, Any]:
    """What a step needs on the page."""
    out: dict[str, Any] = {}
    if step["kind"] == "pdf" and signed_in:
        version = content.current_version(ctx.conn, step["file_id"])
        out["file"] = content.file_view(version) if version else None
    if step["kind"] == "session" and signed_in:
        rows = ctx.conn.execute(
            f"{sessions.ALL} WHERE o.series_id = ? AND o.cancelled = 0 ORDER BY o.starts_at", (step["series_id"],)
        ).fetchall()
        out["next"] = next((r for r in rows if r["ends_at"] > now()), None)
        out["recorded"] = next((r for r in reversed(rows) if r["recording_url"]), None)
        out["can_join"] = sessions.can_join
    return out


@routes.get("/lesson/{lesson_id}")
def lesson(ctx: C, lesson_id: str, step: str = "", asked: bool = False) -> Response:
    found, this = _lesson(ctx, lesson_id)
    member = ctx.need()
    if not ctx.viewer:
        with transaction(ctx.conn):
            ctx.conn.execute(
                "INSERT INTO lesson_seen VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET at = excluded.at",
                (member["id"], lesson_id, now()),
            )
    current = next((s for s in this.steps if s["id"] == step), this.next_step)
    at = [s["id"] for s in this.steps].index(current["id"])
    every = found.lessons
    n = [x.id for x in every].index(lesson_id)
    return ctx.page(
        "lesson.html", course=found, lesson=this, step=current, show=_show(ctx, current), at=at, asked=asked,
        before=f"/lesson/{lesson_id}?step={this.steps[at - 1]['id']}" if at else (f"/lesson/{every[n - 1].id}" if n and every[n - 1].open else ""),
        after=f"/lesson/{lesson_id}?step={this.steps[at + 1]['id']}" if at + 1 < len(this.steps) else (f"/lesson/{every[n + 1].id}" if n + 1 < len(every) and every[n + 1].open else ""),
    )  # fmt: skip


@routes.post("/lesson/{lesson_id}/done/{step_id}")
def done(ctx: C, lesson_id: str, step_id: str, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    found, this = _lesson(ctx, lesson_id)
    if step_id not in {s["id"] for s in this.steps}:
        raise ProblemError(404, "not-found", "Step not found")
    with transaction(ctx.conn):
        cert = courses.tick(ctx.conn, member, step_id, ctx.business, ctx.url)
    if cert:
        return ctx.go(f"/certificate/{cert}/earned")
    ids = [s["id"] for s in this.steps]
    if ids.index(step_id) + 1 < len(ids):
        return ctx.go(f"/lesson/{lesson_id}?step={ids[ids.index(step_id) + 1]}")
    again = courses.load(ctx.conn, found.row["id"], member["id"])
    every = again.lessons if again else []
    n = [x.id for x in every].index(lesson_id)
    following = next((x for x in every[n + 1 :] if x.open), None)
    return ctx.go(f"/lesson/{following.id}" if following else f"/course/{found.row['id']}")


@routes.post("/lesson/{lesson_id}/ask")
def ask(ctx: C, lesson_id: str, question: Annotated[str, Form(max_length=4000)] = "", csrf: Csrf = "") -> Response:
    """Ask privately: it's emailed to the business, and a reply goes straight to the member."""
    member = ctx.change(csrf)
    found, this = _lesson(ctx, lesson_id)
    words = question.strip()
    if words and not throttled(ctx.conn, f"ask:{member['id']}", 10, 60):
        with transaction(ctx.conn):
            ctx.conn.execute(
                "INSERT INTO questions (id, member_id, lesson_id, body, created_at) VALUES (?, ?, ?, ?, ?)",
                (new_id("question"), member["id"], lesson_id, words, now()),
            )
            who = member["name"] or member["email"]
            for to in staff_emails(ctx):
                mailout.queue(
                    ctx.conn, to, f"Question from {who}: {this.title}",
                    f"{who} asked about “{this.title}” in {found.row['title']}:\n\n{words}\n\nReply to this email to answer them.\n",
                    reply_to=member["email"],
                )  # fmt: skip
            data = {"person": events.person(ctx.conn, member["id"]), "lesson": this.title, "question": words}
            events.emit(ctx.conn, "question.asked", data, "/content?tab=questions")
    return ctx.go(f"/lesson/{lesson_id}?asked=1")


@routes.get("/try/{lesson_id}")
def try_lesson(ctx: C, lesson_id: str) -> Response:
    """A lesson anyone may see: its videos and words, but no files or sessions."""
    programme_id = courses.for_lesson(ctx.conn, lesson_id)
    found = courses.load(ctx.conn, programme_id) if programme_id else None
    this = found.lesson(lesson_id) if found else None
    if found is None or this is None or not found.row["published"] or not this.row["preview"]:
        raise ProblemError(404, "not-found", "Lesson not found")
    from .pages import _join

    assert programme_id is not None
    return ctx.page("try.html", lesson=this, course=found, join=_join(ctx, "programme", programme_id))


# ---------------------------------------------------------------------------
# Live sessions


@routes.get("/sessions")
def timetable(ctx: C) -> Response:
    member = ctx.need()
    with transaction(ctx.conn):
        token = sessions.feed_token(ctx.conn, member["id"])
    return ctx.page(
        "sessions.html", soon=sessions.upcoming(ctx.conn, member["id"], 60), past=sessions.past(ctx.conn, member["id"]),
        can_join=sessions.can_join, feed=f"{ctx.url}/calendar/{token}.ics",
    )  # fmt: skip


def _occurrence(ctx: C, occurrence_id: str) -> sqlite3.Row:
    member = ctx.need()
    row: sqlite3.Row | None = ctx.conn.execute(f"{sessions.ALL} WHERE o.id = ?", (occurrence_id,)).fetchone()
    if row is None or row["series_id"] not in sessions.my_series(ctx.conn, member["id"]):
        raise ProblemError(404, "not-found", "Session not found")
    return row


@routes.get("/join/{occurrence_id}")
def join(ctx: C, occurrence_id: str) -> Response:
    o = _occurrence(ctx, occurrence_id)
    if not sessions.can_join(o):
        raise ProblemError(
            403,
            "not-yet",
            "You can't join just now",
            f"{o['title']} is {ctx.when(o['starts_at'])}. The way in opens 15 minutes before.",
        )
    return RedirectResponse(o["way_in"], 303, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@routes.get("/recording/{occurrence_id}")
def recording(ctx: C, occurrence_id: str) -> Response:
    o = _occurrence(ctx, occurrence_id)
    if not o["recording_url"]:
        raise ProblemError(404, "not-found", "There's no recording yet")
    return ctx.page("recording.html", o=o)


@routes.get("/session/{occurrence_id}.ics")
def one_ics(ctx: C, occurrence_id: str) -> Response:
    return _ics(ctx, [_occurrence(ctx, occurrence_id)], "session.ics")


@routes.get("/calendar/{token}.ics")
def feed(ctx: C, token: str) -> Response:
    """For the member's own calendar app, which can't sign in: the address itself is the key."""
    row = ctx.conn.execute(
        "SELECT id FROM members WHERE calendar_token = ? AND calendar_token != ''", (token,)
    ).fetchone()
    if row is None:
        raise ProblemError(404, "not-found", "No such calendar")
    return _ics(ctx, sessions.feed(ctx.conn, row["id"]), "sessions.ics")


def _ics(ctx: C, rows: list[sqlite3.Row], name: str) -> Response:
    return Response(
        sessions.ics(ctx.business, ctx.url, rows), media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={name}", "Cache-Control": "no-store"},
    )  # fmt: skip


# ---------------------------------------------------------------------------
# Certificates


def _certificates(ctx: C, member_id: str) -> list[sqlite3.Row]:
    return ctx.conn.execute(
        "SELECT * FROM certificates WHERE member_id = ? AND revoked_at IS NULL ORDER BY issued_at DESC", (member_id,)
    ).fetchall()


def _certificate(ctx: C, certificate_id: str) -> sqlite3.Row:
    member = ctx.need()
    row: sqlite3.Row | None = ctx.conn.execute(
        "SELECT * FROM certificates WHERE id = ? AND member_id = ?", (certificate_id, member["id"])
    ).fetchone()
    if row is None:
        raise ProblemError(404, "not-found", "Certificate not found")
    return row


@routes.get("/certificate/{certificate_id}")
def get_certificate(ctx: C, certificate_id: str) -> Response:
    row = _certificate(ctx, certificate_id)
    return ctx.page("certificate.html", cert=row, earned=False)


@routes.get("/certificate/{certificate_id}/earned")
def earned(ctx: C, certificate_id: str) -> Response:
    return ctx.page("certificate.html", cert=_certificate(ctx, certificate_id), earned=True)


@routes.get("/certificate/{certificate_id}/pdf")
def certificate_pdf(ctx: C, certificate_id: str) -> Response:
    row = _certificate(ctx, certificate_id)
    data = certificate.pdf(ctx.conn, ctx.where, dict(row), ctx.business, f"{ctx.url}/verify/{row['id']}")
    headers = {
        "Content-Disposition": storage.disposition(f"{row['course']} certificate.pdf", False),
        "Cache-Control": "no-store",
    }
    return Response(data, media_type="application/pdf", headers=headers)


@routes.post("/certificate/{certificate_id}/name")
def rename(ctx: C, certificate_id: str, name: Annotated[str, Form(max_length=200)] = "", csrf: Csrf = "") -> Response:
    ctx.change(csrf)
    row = _certificate(ctx, certificate_id)
    words = " ".join(name.split())
    if row["renamed"] or row["revoked_at"]:
        raise ProblemError(
            409, "renamed", "The name's been changed once already", "Get in touch to have it changed again."
        )
    if words and words != row["name"]:
        with transaction(ctx.conn):
            ctx.conn.execute("UPDATE certificates SET name = ?, renamed = 1 WHERE id = ?", (words, certificate_id))
    return ctx.go(f"/certificate/{certificate_id}")


@routes.get("/verify/{certificate_id}")
def verify(ctx: C, certificate_id: str) -> Response:
    """Public: whether a certificate's real, and nothing else about the member."""
    if throttled(ctx.conn, f"verify:{visitor_ip(ctx.request)}", 100, 60):
        raise ProblemError(429, "slow-down", "Too many tries", "Wait a while, then try again.")
    row = ctx.conn.execute("SELECT * FROM certificates WHERE id = ?", (certificate_id.upper(),)).fetchone()
    return ctx.page("verify.html", 200 if row else 404, cert=row)
