"""Time in the account's time zone: what "today" means for due dates and digests."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def zone(conn: sqlite3.Connection) -> ZoneInfo:
    from .api.settings import general

    try:
        return ZoneInfo(general(conn).timezone)
    except (KeyError, ValueError):
        return ZoneInfo("UTC")


def utcnow() -> datetime:
    return datetime.now(UTC)


def local_now(conn: sqlite3.Connection, moment: datetime | None = None) -> datetime:
    return (moment or utcnow()).astimezone(zone(conn))


def today(conn: sqlite3.Connection, moment: datetime | None = None) -> date:
    return local_now(conn, moment).date()


def to_utc_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def due_at(conn: sqlite3.Connection, due_date: str | None, due_time: str | None) -> str | None:
    """The UTC moment a task is due: its time, or the end of its day."""
    if not due_date:
        return None
    day = date.fromisoformat(due_date)
    if due_time:
        hour, minute = (int(x) for x in due_time.split(":"))
        local = datetime.combine(day, time(hour, minute), tzinfo=zone(conn))
    else:
        local = datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=zone(conn)) - timedelta(milliseconds=1)
    return to_utc_iso(local)
