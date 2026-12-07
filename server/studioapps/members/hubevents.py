"""Telling StudioHub what happened, for its activity feed and automations (contract 2 events,
StudioHub design §4.3).

Behind the hub only. `queue()` runs inside the transaction that makes the change, so an event is
saved with its change or not at all; a thread sends it a moment later
(`POST /_hub/api/apps/members/events`), and keeps trying for a day if the hub can't be reached.
Each has its own id, so sending one twice is harmless.

"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any

from . import tenancy
from .config import APP_FOLDER, Place, Settings
from .db import connect, now, transaction
from .eventlist import EVENTS
from .ids import new_id

log = logging.getLogger("members.hub")

KEEP = timedelta(days=1)
RETRY_AFTER = (5, 15, 60, 300, 900, 3600)  # seconds after each failed try; the last one repeats

MANIFEST_EVENTS: list[dict[str, Any]] = [
    {"type": kind, "summary": words, "feed": feed, "example": example}
    for kind, (words, feed, example) in EVENTS.items()
]

_TYPES = frozenset(e["type"] for e in MANIFEST_EVENTS)

enabled = False
"""Behind StudioHub: set when the app starts."""

RUN: ContextVar[str | None] = ContextVar("hub_run", default=None)
"""The automation run behind the current change, if any (hubactions.py)."""
AUTOMATION: ContextVar[str | None] = ContextVar("hub_automation", default=None)
"""Its automation's name."""


# ---------------------------------------------------------------------------
# Saved with the change


_waiting: dict[str, float] = {}
"""Account databases with something to send, and until when to keep looking (the change may
not be saved yet when it's queued)."""
_waiting_lock = threading.Lock()


def queue(conn: sqlite3.Connection, kind: str, data: dict[str, Any], link: str = "") -> None:
    """Call inside the transaction that makes the change (events.emit does)."""
    if not enabled or kind not in _TYPES:
        return
    conn.execute(
        "INSERT INTO hub_events (id, type, occurred_at, data, link, caused_by, automation, next_attempt_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (new_id("event"), kind, now(), json.dumps(data, default=str), link, RUN.get(), AUTOMATION.get(), now()),
    )
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    with _waiting_lock:
        _waiting[path] = time.monotonic() + 5


# ---------------------------------------------------------------------------
# Sent a moment later


def _post(settings: Settings, body: dict[str, Any]) -> None:
    request = urllib.request.Request(
        f"{settings.hub_url}/_hub/api/apps/{APP_FOLDER}/events",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.app_credential}"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # the hub's internal address
        response.read()


send: Callable[[Settings, dict[str, Any]], None] = _post
"""Replaced in tests."""


def _body(settings: Settings, row: sqlite3.Row, account: str) -> dict[str, Any]:
    data = json.loads(row["data"])
    return {
        "id": row["id"],
        "type": row["type"],
        "account": account,
        "occurred_at": row["occurred_at"],
        "actor": {"type": "automation", "name": row["automation"] or ""} if row["caused_by"] else None,
        "data": data,
        "caused_by": row["caused_by"],
        "link": settings.prefix + row["link"] if row["link"] else None,
    }


def _refused(exc: Exception) -> bool:
    """The hub answered, and asking again won't change its mind."""
    return isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 404, 413, 422)


def deliver(settings: Settings, where: Place, account: str) -> int:
    """Send one account's events, oldest first. Returns how many went."""
    conn = connect(where.database_path)
    sent = 0
    try:
        moment = datetime.now(UTC)
        stale = (moment - KEEP).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        for row in conn.execute(
            "SELECT * FROM hub_events WHERE next_attempt_at <= ? ORDER BY id LIMIT 500", (now(),)
        ).fetchall():
            try:
                send(settings, _body(settings, row, account))
                sent += 1
            except Exception as exc:
                if not _refused(exc) and row["occurred_at"] > stale:
                    wait = RETRY_AFTER[min(row["attempts"], len(RETRY_AFTER) - 1)]
                    later = (moment + timedelta(seconds=wait)).isoformat(timespec="milliseconds")
                    with transaction(conn):
                        conn.execute(
                            "UPDATE hub_events SET attempts = attempts + 1, next_attempt_at = ? WHERE id = ?",
                            (later.replace("+00:00", "Z"), row["id"]),
                        )
                    break  # the hub's away: the rest would fail too, and they go in order
                log.warning("StudioHub didn't take %s for %s: %s", row["type"], account, exc)
            with transaction(conn):
                conn.execute("DELETE FROM hub_events WHERE id = ?", (row["id"],))
    finally:
        conn.close()
    return sent


def deliver_all(settings: Settings, only: set[str] | None = None) -> int:
    """Every account's (or only those whose database is named)."""
    if not (settings.hub_url and settings.app_credential):
        return 0
    main = connect(settings.database_path)
    try:
        places = [(p, tenancy.get(main, p.account_id)["hub_name"]) for p in tenancy.active_places(main, settings)]
    finally:
        main.close()
    sent = 0
    for where, account in places:
        path = where.database_path
        if path.exists() and (only is None or str(path.resolve()) in only):
            try:
                sent += deliver(settings, where, account)
            except Exception:
                log.exception("Couldn't send %s's events to StudioHub", account)
    return sent


def _take_waiting() -> set[str]:
    from pathlib import Path

    moment = time.monotonic()
    with _waiting_lock:
        found = {str(Path(p).resolve()) for p in _waiting}
        for path in [p for p, until in _waiting.items() if until < moment]:
            del _waiting[path]
    return found


def keep_sending(settings: Settings, stop: threading.Event, tick: float = 1.0, sweep: float = 60.0) -> None:
    """The sending thread: accounts with something new each second, all of them each minute."""
    last = -sweep
    while not stop.wait(tick):
        try:
            moment = time.monotonic()
            if moment - last >= sweep:
                last = moment
                deliver_all(settings)
            elif only := _take_waiting():
                deliver_all(settings, only)
        except Exception:
            log.exception("Couldn't send events to StudioHub")
