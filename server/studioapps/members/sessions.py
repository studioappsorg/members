"""Live sessions: group meetings at set times, for people who have the products that include them.

A series has a first time and may repeat. Its times are local to the business, so a 7pm session stays
at 7pm when the clocks change; each occurrence is kept in UTC and shown in the member's own time zone.
The way in is only given out from 15 minutes before the start, never written into a page or calendar.
"""

from __future__ import annotations

import calendar
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import access, mailout, portal
from .config import Settings
from .db import connect, now, transaction
from .ids import new_id
from .worker import JOBS, Job

EARLY = timedelta(minutes=15)
MOST = 200


def slots(starts: str, repeats: str, until: str | None) -> list[str]:
    """Every local start time a repeat gives."""
    first = datetime.fromisoformat(starts)
    out, n = [first], 1
    while repeats != "none" and until and len(out) < MOST:
        if repeats == "monthly":
            year, month = divmod(first.year * 12 + first.month - 1 + n, 12)
            at = first.replace(year=year, month=month + 1, day=min(first.day, calendar.monthrange(year, month + 1)[1]))
        else:
            at = first + timedelta(weeks=n * (1 if repeats == "weekly" else 2))
        if at.date().isoformat() > until:
            break
        out.append(at)
        n += 1
    return [s.strftime("%Y-%m-%dT%H:%M") for s in out]


def to_utc(local: str, zone: str) -> datetime:
    return datetime.fromisoformat(local).replace(tzinfo=ZoneInfo(zone)).astimezone(UTC)


def spread(conn: sqlite3.Connection, series_id: str) -> None:
    """Call inside a transaction. Bring a series' occurrences in line with its times. Those already
    past stay as they were, and so do ones that have been moved, cancelled or recorded."""
    s = conn.execute("SELECT * FROM series WHERE id = ?", (series_id,)).fetchone()
    wanted = slots(s["starts"], s["repeats"], s["until"])
    for o in conn.execute("SELECT * FROM occurrences WHERE series_id = ?", (series_id,)).fetchall():
        kept = o["moved"] or o["cancelled"] or o["recording_url"]
        if o["starts_at"] > now() and o["slot"] not in wanted and not kept:
            conn.execute("DELETE FROM occurrences WHERE id = ?", (o["id"],))
    for slot in wanted:
        start = to_utc(slot, s["timezone"])
        end = start + timedelta(minutes=s["minutes"])
        old = conn.execute("SELECT * FROM occurrences WHERE series_id = ? AND slot = ?", (series_id, slot)).fetchone()
        if old is None:
            conn.execute(
                "INSERT INTO occurrences (id, series_id, slot, starts_at, ends_at) VALUES (?, ?, ?, ?, ?)",
                (new_id("occurrence"), series_id, slot, access.iso(start), access.iso(end)),
            )
        elif not old["moved"] and old["starts_at"] > now():
            conn.execute(
                "UPDATE occurrences SET starts_at = ?, ends_at = ? WHERE id = ?",
                (access.iso(start), access.iso(end), old["id"]),
            )


ALL = (
    "SELECT o.*, s.title, s.description, s.minutes, s.remind_day, s.remind_hour,"
    " CASE WHEN o.join_url != '' THEN o.join_url ELSE s.join_url END AS way_in"
    " FROM occurrences o JOIN series s ON s.id = o.series_id"
)


def _links(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(product, series): sessions a product opens, itself or through a course they're a step in."""
    rows = conn.execute(
        "SELECT product_id, target_id FROM unlocks WHERE kind = 'series' UNION"
        " SELECT u.product_id, s.series_id FROM steps s JOIN lessons l ON l.id = s.lesson_id"
        " JOIN modules m ON m.id = l.module_id JOIN programmes p ON p.id = m.programme_id AND p.published = 1"
        " JOIN unlocks u ON u.kind = 'programme' AND u.target_id = m.programme_id WHERE s.series_id IS NOT NULL"
    )
    return [(r[0], r[1]) for r in rows]


def my_series(conn: sqlite3.Connection, member_id: str) -> set[str]:
    products = access.live_products(conn, member_id)
    return {series for product, series in _links(conn) if product in products}


def _mine(conn: sqlite3.Connection, member_id: str, where: str, order: str, *params: Any) -> list[sqlite3.Row]:
    ids = list(my_series(conn, member_id))
    marks = ",".join("?" * len(ids))
    return conn.execute(
        f"{ALL} WHERE o.series_id IN ({marks}) AND {where} ORDER BY {order}", (*ids, *params)
    ).fetchall()


def upcoming(conn: sqlite3.Connection, member_id: str, limit: int = 20) -> list[sqlite3.Row]:
    """Sessions under way or to come."""
    return _mine(conn, member_id, "o.ends_at > ? AND o.cancelled = 0", "o.starts_at LIMIT ?", now(), limit)


def past(conn: sqlite3.Connection, member_id: str, limit: int = 100) -> list[sqlite3.Row]:
    return _mine(
        conn,
        member_id,
        "o.ends_at <= ? AND o.cancelled = 0 AND o.recording_url != ''",
        "o.starts_at DESC LIMIT ?",
        now(),
        limit,
    )


def can_join(o: sqlite3.Row) -> bool:
    start = datetime.fromisoformat(o["starts_at"])
    return bool(o["way_in"]) and not o["cancelled"] and start - EARLY <= datetime.now(UTC) and o["ends_at"] > now()


def who(conn: sqlite3.Connection, series_id: str) -> list[sqlite3.Row]:
    """The members a series is for."""
    ids = [product for product, series in _links(conn) if series == series_id]
    marks = ",".join(f":p{n}" for n in range(len(ids)))
    params = {f"p{n}": i for n, i in enumerate(ids)} | {"now": now()}
    return conn.execute(
        f"SELECT DISTINCT m.* FROM members m JOIN grants g ON g.member_id = m.id WHERE g.product_id IN ({marks}) AND {access.LIVE}"
        " ORDER BY m.email",
        params,
    ).fetchall()


def when(o: sqlite3.Row, zone: ZoneInfo) -> str:
    d = datetime.fromisoformat(o["starts_at"]).astimezone(zone)
    return f"{d:%A} {d.day} {d:%B} at {d.strftime('%I:%M %p').lstrip('0').lower()} ({d:%Z})"


# ---------------------------------------------------------------------------
# Emails


def remind(conn: sqlite3.Connection, business: str, url: str) -> int:
    """Queue the reminders that are due: a day before, and an hour before."""
    sent = 0
    moment = datetime.now(UTC)
    soon = conn.execute(
        f"{ALL} WHERE o.cancelled = 0 AND o.starts_at > ? AND o.starts_at <= ?", (now(), access.utc_in(hours=24))
    ).fetchall()
    for o in soon:
        left = datetime.fromisoformat(o["starts_at"]) - moment
        if left <= timedelta(hours=1):
            kind, wanted = "hour", o["remind_hour"]
        elif left > timedelta(hours=2):
            kind, wanted = "day", o["remind_day"]
        else:
            continue  # too late for one and too early for the other
        if not wanted:
            continue
        told = {
            r[0]
            for r in conn.execute(
                "SELECT member_id FROM reminders WHERE occurrence_id = ? AND kind = ?", (o["id"], kind)
            )
        }
        with transaction(conn):
            for m in who(conn, o["series_id"]):
                if m["id"] in told:
                    continue
                conn.execute("INSERT INTO reminders VALUES (?, ?, ?)", (o["id"], m["id"], kind))
                time = when(o, portal.member_zone(conn, m))
                lead = "starts within the hour" if kind == "hour" else "is coming up"
                mailout.queue(
                    conn, m["email"], f"{o['title']}: {time}",
                    f"{o['title']} {lead}.\n\n{time}\n\nJoin from your library, from 15 minutes before it starts:\n"
                    f"{url}/sessions\n\n{business}\n",
                )  # fmt: skip
                sent += 1
    return sent


def tell_cancelled(conn: sqlite3.Connection, o: sqlite3.Row, business: str) -> None:
    """Call inside a transaction."""
    for m in who(conn, o["series_id"]):
        time = when(o, portal.member_zone(conn, m))
        mailout.queue(
            conn, m["email"], f"Cancelled: {o['title']}, {time}", f"{o['title']} on {time} has been cancelled.\n\n{business}\n"
        )  # fmt: skip


def run(settings: Settings) -> None:
    for where, row in access.each_account(settings):
        conn = connect(where.database_path)
        try:
            remind(conn, row["name"] or "Members", portal.home_url(settings, where))
        finally:
            conn.close()


JOBS.append(Job("sessions", 60, run))


# ---------------------------------------------------------------------------
# Calendars


def feed_token(conn: sqlite3.Connection, member_id: str) -> str:
    row = conn.execute("SELECT calendar_token FROM members WHERE id = ?", (member_id,)).fetchone()
    if row["calendar_token"]:
        return str(row["calendar_token"])
    token = secrets.token_urlsafe(24)
    conn.execute("UPDATE members SET calendar_token = ? WHERE id = ?", (token, member_id))
    return token


def _text(value: str) -> str:
    for a, b in (("\\", "\\\\"), (";", r"\;"), (",", "\\,"), ("\r", ""), ("\n", "\\n")):
        value = value.replace(a, b)
    return value


def _fold(line: str) -> str:
    """Calendar lines are at most 75 bytes; longer ones carry on after a space."""
    out, part = [], b""
    for ch in line:
        if len(part) + len(ch.encode()) > 73:
            out.append(part)
            part = b" "
        part += ch.encode()
    return b"\r\n".join([*out, part]).decode()


def ics(business: str, url: str, rows: list[sqlite3.Row]) -> str:
    def stamp(value: str) -> str:
        return datetime.fromisoformat(value).strftime("%Y%m%dT%H%M%SZ")

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Studio Apps//Members//EN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{_text(business)}", "REFRESH-INTERVAL;VALUE=DURATION:PT2H", "X-PUBLISHED-TTL:PT2H"]  # fmt: skip
    for o in rows:
        about = "\n\n".join(x for x in (o["description"], f"Join from {url}/sessions") if x)
        lines += [
            "BEGIN:VEVENT", f"UID:{o['id']}@members", f"DTSTAMP:{stamp(now())}", f"DTSTART:{stamp(o['starts_at'])}",
            f"DTEND:{stamp(o['ends_at'])}", f"SUMMARY:{_text(o['title'])}", f"DESCRIPTION:{_text(about)}",
            f"URL:{url}/sessions", f"STATUS:{'CANCELLED' if o['cancelled'] else 'CONFIRMED'}", "END:VEVENT",
        ]  # fmt: skip
    return "\r\n".join(_fold(x) for x in [*lines, "END:VCALENDAR"]) + "\r\n"


def feed(conn: sqlite3.Connection, member_id: str) -> list[sqlite3.Row]:
    """The last month's and everything to come, cancelled ones marked so calendars drop them."""
    return _mine(conn, member_id, "o.ends_at > ?", "o.starts_at LIMIT 500", access.utc_in(days=-30))
