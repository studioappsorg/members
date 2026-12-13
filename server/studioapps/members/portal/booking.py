"""Booking classes in the member area (behind StudioHub, with Bookings).

The member is signed in here, so Members books for them: it asks Bookings for the timetable and
to give them a place, through the hub. For a class that needs a pack, Members holds the classes
first (they're Members' own), then asks Bookings to book with that hold as the place's
`credit_ref`; if Bookings can't (the last place just went), the hold is given back.

Cancelling asks Bookings, which says whether it was before the cut-off; Members then gives the
classes back, or uses them.

Copyright (c) 2026 Gavin Melhuish
MIT License; see LICENSE in the project root.
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi.responses import Response

from .. import credits, hubanswers, tenancy
from ..config import Settings
from ..db import transaction
from ..ids import new_id
from . import C, Csrf, home_url, routes


class NotHere(Exception):
    """Booking isn't available: not behind the hub, or no Bookings."""


def _ask(ctx: C, name: str, body: dict[str, Any]) -> dict[str, Any]:
    settings: Settings = ctx.request.app.state.settings
    if not settings.hub:
        raise NotHere
    try:
        return hubanswers.ask(settings, tenancy.hub_name(settings, ctx.where.account_id), "bookings", name, body)
    except hubanswers.AskError as exc:
        if exc.status in (0, 403) or (exc.status == 404 and "/ask/" in str(exc.body.get("instance", ""))):
            raise NotHere from exc
        raise


def _unavailable(ctx: C) -> Response:
    return ctx.page("book.html", unavailable=True, days={}, mine=[], queued=[], credit_lines=[], start=None)


def _day_name(ctx: C, day: str) -> str:
    d = date.fromisoformat(day)
    today = datetime.now(ctx.zone).date()
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return f"{d:%A} {d.day} {d:%B}"


@routes.get("/book")
def timetable(ctx: C, start: str = "", booked: str = "", cancelled: str = "", waiting: str = "") -> Response:
    member = ctx.need()
    today = datetime.now(ctx.zone).date()
    try:
        first = max(date.fromisoformat(start), today) if start else today
    except ValueError:
        first = today
    try:
        week = _ask(ctx, "classes.upcoming", {"start": first.isoformat(), "days": 7, "tz": str(ctx.zone),
                                              "email": member["email"]})  # fmt: skip
        everything = _ask(ctx, "classes.mine", {"email": member["email"]})
        mine, queued = everything["places"], everything.get("waiting", [])
    except NotHere:
        return _unavailable(ctx)
    except hubanswers.AskError as exc:
        return ctx.page("book.html", problem=str(exc.body.get("title") or "Booking isn't working just now"),
                        days={}, mine=[], queued=[], credit_lines=credits.for_member(ctx.conn, member["id"]), start=first)  # fmt: skip
    return ctx.page(
        "book.html",
        days={_day_name(ctx, d): s for d, s in week["days"].items()},
        mine=mine, queued=queued, waiting=waiting, cutoff=week.get("cutoff_minutes", 120),
        credit_lines=credits.for_member(ctx.conn, member["id"]),
        start=first, earlier=first - timedelta(days=7) if first > today else None, later=first + timedelta(days=7),
        booked=booked, cancelled=cancelled,
    )  # fmt: skip


@routes.get("/book/{session_id}")
def one_class(ctx: C, session_id: str) -> Response:
    member = ctx.need()
    try:
        s = _ask(ctx, "classes.session", {"session_id": session_id, "email": member["email"]})
    except NotHere:
        return _unavailable(ctx)
    except hubanswers.AskError:
        return ctx.page("book_one.html", s=None, gone=True)
    lines = credits.for_member(ctx.conn, member["id"])
    have = next((c for c in lines if c["kind"] == s["credit_kind"]), None)
    enough = have is not None and (have["unlimited"] or have["count"] >= s["credit_cost"])
    packs = [] if enough or not s["needs_credit"] else hubanswers.packs(ctx.conn, s["credit_kind"], home_url(
        ctx.request.app.state.settings, ctx.where))  # fmt: skip
    return ctx.page("book_one.html", s=s, have=have, enough=enough, packs=packs, gone=False,
                    label=credits.label)  # fmt: skip


@routes.post("/book/{session_id}")
def book(ctx: C, session_id: str, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    try:
        s = _ask(ctx, "classes.session", {"session_id": session_id, "email": member["email"]})
    except NotHere:
        return _unavailable(ctx)
    except hubanswers.AskError:
        return ctx.page("book_one.html", s=None, gone=True)
    if s.get("booking_id"):
        return ctx.go(f"/book?booked={s['booking_id']}")
    ref = ""
    if s["needs_credit"]:
        ref = new_id("credit_move").replace("crm_", "mbk_")
        try:
            with transaction(ctx.conn):
                credits.hold(ctx.conn, member["id"], s["credit_kind"], ref, count=int(s["credit_cost"]),
                             at=s["start_utc"], detail=s.get("detail") or s["title"], by="Member area")  # fmt: skip
        except credits.NoCredit:
            return ctx.go(f"/book/{session_id}")
    try:
        done = _ask(ctx, "classes.book", {"session_id": session_id, "email": member["email"],
                                          "name": member["name"] or member["email"], "tz": str(ctx.zone),
                                          "credit_ref": ref})  # fmt: skip
    except (NotHere, hubanswers.AskError) as exc:
        if ref:
            with transaction(ctx.conn):
                credits.give_back(ctx.conn, ref, "Couldn't book the place", by="Member area")
        title = exc.body.get("title") if isinstance(exc, hubanswers.AskError) else "Booking isn't available here"
        return ctx.page("book_one.html", s=s, have=None, enough=True, packs=[], gone=False, failed=title,
                        label=credits.label)  # fmt: skip
    return ctx.go(f"/book?booked={done['booking_id']}")


@routes.post("/bookings/{booking_id}/cancel")
def cancel(ctx: C, booking_id: str, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    try:
        done = _ask(ctx, "classes.cancel", {"booking_id": booking_id, "email": member["email"]})
    except NotHere:
        return _unavailable(ctx)
    except hubanswers.AskError:
        return ctx.go("/book?cancelled=failed")
    if done.get("credit_ref"):
        with transaction(ctx.conn):
            if done.get("credit") == "use":
                credits.use(ctx.conn, done["credit_ref"], "Cancelled late", by="Member area")
            else:
                credits.give_back(ctx.conn, done["credit_ref"], "Cancelled in time", by="Member area")
    return ctx.go(f"/book?cancelled={'late' if done.get('late') else 'yes'}")


# ---------------------------------------------------------------------------
# Waiting lists


@routes.post("/wait/{session_id}")
def join_waitlist(ctx: C, session_id: str, csrf: Csrf = "") -> Response:
    member = ctx.change(csrf)
    try:
        _ask(ctx, "classes.wait", {"session_id": session_id, "email": member["email"],
                                   "name": member["name"] or member["email"], "tz": str(ctx.zone)})  # fmt: skip
    except NotHere:
        return _unavailable(ctx)
    except hubanswers.AskError as exc:
        if exc.body.get("type", "").endswith("/not-full"):
            return ctx.go(f"/book/{session_id}")
        return ctx.go("/book?waiting=failed")
    return ctx.go("/book?waiting=yes")


@routes.post("/waiting/{entry_id}/{what}")
def answer_offer(ctx: C, entry_id: str, what: str, csrf: Csrf = "") -> Response:
    """Leave the list, let an offered place go, or take it (holding the class first)."""
    member = ctx.change(csrf)
    if what not in ("leave", "decline", "accept"):
        return ctx.go("/book")
    if what != "accept":
        try:
            _ask(ctx, f"classes.{what}", {"entry_id": entry_id, "email": member["email"]})
        except NotHere:
            return _unavailable(ctx)
        except hubanswers.AskError:
            return ctx.go("/book?waiting=failed")
        return ctx.go(f"/book?waiting={'left' if what == 'leave' else 'declined'}")
    try:
        mine = _ask(ctx, "classes.mine", {"email": member["email"]})
    except NotHere:
        return _unavailable(ctx)
    offer = next((w for w in mine.get("waiting", []) if w["id"] == entry_id), None)
    if offer is None or offer["status"] != "offered":
        return ctx.go("/book?waiting=gone")
    ref = ""
    if offer["needs_credit"]:
        ref = new_id("credit_move").replace("crm_", "mbk_")
        try:
            with transaction(ctx.conn):
                credits.hold(ctx.conn, member["id"], offer["credit_kind"], ref, count=int(offer["credit_cost"]),
                             at=offer["start_utc"], detail=offer.get("detail") or offer["title"], by="Member area")  # fmt: skip
        except credits.NoCredit:
            return ctx.go(f"/book/{offer['session_id']}")
    try:
        done = _ask(ctx, "classes.accept", {"entry_id": entry_id, "email": member["email"], "credit_ref": ref})
    except (NotHere, hubanswers.AskError):
        if ref:
            with transaction(ctx.conn):
                credits.give_back(ctx.conn, ref, "Couldn't take the place", by="Member area")
        return ctx.go("/book?waiting=gone")
    return ctx.go(f"/book?booked={done['booking_id']}")


def glance(ctx: C, member: Any) -> dict[str, Any] | None:
    """For the home page: their next class and the next few to book (today's, or the next day
    with classes). None when booking isn't here or Bookings can't be reached just now."""
    if not ctx.books:
        return None
    today = datetime.now(ctx.zone).date()
    try:
        mine = _ask(ctx, "classes.mine", {"email": member["email"]})
        week = _ask(ctx, "classes.upcoming", {"start": today.isoformat(), "days": 7, "tz": str(ctx.zone),
                                              "email": member["email"]})  # fmt: skip
    except (NotHere, hubanswers.AskError):
        return None
    days = [(d, [s for s in found if not s["booking_id"]]) for d, found in week["days"].items()]
    first: tuple[str | None, list[dict[str, Any]]] = next(((d, found) for d, found in days if found), (None, []))
    offers = [w for w in mine.get("waiting", []) if w["status"] == "offered"]
    return {"next": (mine["places"] or [None])[0], "cutoff": mine.get("cutoff_minutes", 120),
            "day": _day_name(ctx, first[0]) if first[0] else None, "classes": first[1][:3], "offers": offers}  # fmt: skip
