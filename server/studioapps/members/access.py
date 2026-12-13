"""Access: who can reach what, and until when.

Every right is a grant: a member, a product, a start, an end (or none) and where it came from.
`can_use` is the only place that decides whether a member may have something; everything that
shows or hands over content asks it.

Staff see and change access a product at a time. If someone has two grants for a product (bought
it, and it came with something else), switching it off switches both off.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from . import clock, credits, tenancy
from .audit import actor_name
from .auth import Principal
from .config import Settings
from .db import connect, now, transaction
from .errors import ProblemError, not_found
from .ids import new_id
from .worker import JOBS, Job

# A grant that gives access at :now.
LIVE = "g.enabled = 1 AND g.removed_at IS NULL AND g.starts_at <= :now AND (g.ends_at IS NULL OR g.ends_at > :now)"


def iso(moment: datetime) -> str:
    return clock.to_utc_iso(moment)


def live_products(conn: sqlite3.Connection, member_id: str, moment: str | None = None) -> set[str]:
    """The products a member can use right now."""
    return {
        r[0]
        for r in conn.execute(
            f"SELECT DISTINCT g.product_id FROM grants g WHERE g.member_id = :m AND {LIVE}",
            {"m": member_id, "now": moment or now()},
        )
    }


def can_use(conn: sqlite3.Connection, member_id: str, product_ids: set[str] | list[str]) -> bool:
    """May this member have something any of these products unlocks?"""
    return bool(live_products(conn, member_id) & set(product_ids))


# ---------------------------------------------------------------------------
# Changing access (always inside a transaction)


def note_event(
    conn: sqlite3.Connection, member_id: str, product_id: str, action: str, detail: str = "",
    who: Principal | None = None, grant_id: str | None = None, by: str = "",
) -> None:  # fmt: skip
    name = actor_name(who) if who else by or "Members"
    conn.execute(
        "INSERT INTO grant_events (id, grant_id, member_id, product_id, action, detail, by_name, at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (new_id("grant_event"), grant_id, member_id, product_id, action, detail, name, now()),
    )


def give(
    conn: sqlite3.Connection, member_id: str, product_id: str, source: str, ends_at: str | None = None,
    note: str = "", who: Principal | None = None, parent_id: str | None = None, order_id: str | None = None,
    starts_at: str | None = None,
) -> str:  # fmt: skip
    from . import events

    had = product_id in live_products(conn, member_id)
    grant_id = new_id("grant")
    conn.execute(
        "INSERT INTO grants (id, member_id, product_id, source, starts_at, ends_at, parent_id, order_id, note,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (grant_id, member_id, product_id, source, starts_at or now(), ends_at, parent_id, order_id, note, now()),
    )
    detail = f"until {ends_at[:10]}" if ends_at else "for good"
    note_event(conn, member_id, product_id, "given", f"{detail}{': ' + note if note else ''}", who, grant_id)
    credits.for_grant(conn, grant_id)
    if not had and source != "import" and product_id in live_products(conn, member_id):
        events.membership(conn, "member.joined", member_id, product_id)
    return grant_id


def _maybe_left(conn: sqlite3.Connection, member_id: str, product_id: str) -> None:
    from . import events

    if product_id not in live_products(conn, member_id):
        events.membership(conn, "member.left", member_id, product_id)


def remove(conn: sqlite3.Connection, grant_id: str, why: str, who: Principal | None = None) -> None:
    row = conn.execute("SELECT * FROM grants WHERE id = ? AND removed_at IS NULL", (grant_id,)).fetchone()
    if row is not None:
        conn.execute("UPDATE grants SET removed_at = ? WHERE id = ?", (now(), grant_id))
        credits.grant_removed(conn, grant_id)
        note_event(conn, row["member_id"], row["product_id"], "removed", why, who, grant_id)
        _maybe_left(conn, row["member_id"], row["product_id"])


def current_grants(conn: sqlite3.Connection, member_id: str, product_id: str) -> list[sqlite3.Row]:
    """Grants that haven't been removed, whether or not they've ended."""
    return conn.execute(
        "SELECT * FROM grants WHERE member_id = ? AND product_id = ? AND removed_at IS NULL ORDER BY id",
        (member_id, product_id),
    ).fetchall()


def end_of_day(conn: sqlite3.Connection, day: str) -> str:
    """The end of a date where the business is, in UTC."""
    try:
        chosen = date.fromisoformat(day)
    except ValueError as exc:
        raise ProblemError(422, "bad-date", "That isn't a date", "Use the form 2026-12-31.") from exc
    local = datetime.combine(chosen + timedelta(days=1), time(0), tzinfo=clock.zone(conn))
    return iso(local - timedelta(milliseconds=1))


def change(
    conn: sqlite3.Connection, member_id: str, product_id: str, who: Principal,
    enabled: bool | None = None, ends_at: str | None = None, permanent: bool = False,
    removed: bool = False, note: str = "", with_included: bool = False,
) -> None:  # fmt: skip
    """Staff changing a member's access to one product."""
    grants = current_grants(conn, member_id, product_id)
    if not grants:
        raise not_found("Access to that product", product_id)
    for g in grants:
        targets = [g]
        if with_included:
            targets += conn.execute("SELECT * FROM grants WHERE parent_id = ? AND removed_at IS NULL", (g["id"],))
        for t in targets:
            if removed:
                remove(conn, t["id"], note, who)
                conn.execute("UPDATE grants SET removed_by = 'staff' WHERE id = ?", (t["id"],))
            elif enabled is not None and bool(t["enabled"]) != enabled:
                conn.execute("UPDATE grants SET enabled = ? WHERE id = ?", (int(enabled), t["id"]))
                note_event(
                    conn, member_id, t["product_id"], "enabled" if enabled else "disabled", note, who, t["id"]
                )  # fmt: skip
    if not removed and (permanent or ends_at):
        end = None if permanent else ends_at
        for g in grants:
            conn.execute("UPDATE grants SET ends_at = ?, end_noted = 0 WHERE id = ?", (end, g["id"]))
            credits.grant_end_moved(conn, g["id"], end)
        what = "made permanent" if permanent else f"now ends {str(ends_at)[:10]}"
        note_event(conn, member_id, product_id, "end changed", f"{what}{': ' + note if note else ''}", who)


# ---------------------------------------------------------------------------
# What someone holds, as the library and the staff's member page show it


def holdings(conn: sqlite3.Connection, member_id: str, moment: str | None = None) -> list[dict[str, Any]]:
    """One entry per product, the best right winning: permanent over dated, active over ended."""
    at = moment or now()
    rows = conn.execute(
        "SELECT g.*, p.name, p.slug, p.type, p.summary, p.image_url, o.provider FROM grants g"
        " LEFT JOIN orders o ON o.id = g.order_id"
        " JOIN products p ON p.id = g.product_id"
        " WHERE g.member_id = ? AND g.removed_at IS NULL ORDER BY g.id DESC",
        (member_id,),
    ).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for r in rows:
        ended = r["ends_at"] is not None and r["ends_at"] <= at
        if not r["enabled"]:
            state = "disabled"
        elif ended:
            state = "ended"
        elif r["starts_at"] > at:
            state = "upcoming"
        else:
            state = "active"
        entry = {
            "product_id": r["product_id"], "name": r["name"], "slug": r["slug"], "type": r["type"],
            "summary": r["summary"], "image_url": r["image_url"], "state": state, "source": "paypal" if r["provider"] == "paypal" else r["source"],
            "starts_at": r["starts_at"], "ends_at": r["ends_at"], "permanent": r["ends_at"] is None,
            "grant_id": r["id"], "parent_id": r["parent_id"], "note": r["note"], "order_id": r["order_id"],
        }  # fmt: skip
        best = found.get(r["product_id"])
        if best is None or _rank(entry) > _rank(best):
            found[r["product_id"]] = entry
    for entry in found.values():  # one period following on from another reads as one
        if entry["state"] != "active":
            continue
        while entry["ends_at"]:
            on = [r for r in rows if r["product_id"] == entry["product_id"] and r["enabled"] and r["starts_at"] <= entry["ends_at"]
                  and (r["ends_at"] is None or r["ends_at"] > entry["ends_at"])]  # fmt: skip
            if not on:
                break
            entry["ends_at"] = on[0]["ends_at"]
            entry["permanent"] = entry["ends_at"] is None
    _add_billing(conn, member_id, found)
    return sorted(found.values(), key=lambda e: e["starts_at"], reverse=True)


def _add_billing(conn: sqlite3.Connection, member_id: str, found: dict[str, dict[str, Any]]) -> None:
    """How each is being paid for, and what came with what."""
    for r in conn.execute(
        "SELECT * FROM subscriptions WHERE member_id = ? AND status != 'cancelled' ORDER BY id", (member_id,)
    ):
        if r["product_id"] in found:
            found[r["product_id"]] |= {
                "billing": "" if r["status"] == "completed" or r["must_cancel"] else "charging",
                "subscription": r["status"], "paid_until": r["paid_until"], "payments": r["payments"],
                "of_payments": r["of_payments"],
            }  # fmt: skip
    for r in conn.execute(
        "SELECT g.product_id, p.product_id AS parent, pr.name FROM grants g JOIN grants p ON p.id = g.parent_id"
        " JOIN products pr ON pr.id = p.product_id WHERE g.member_id = ? AND g.removed_at IS NULL",
        (member_id,),
    ):
        if r["product_id"] in found:
            found[r["product_id"]]["included_with"] = r["name"]
            if r["parent"] in found:
                found[r["parent"]].setdefault("brings", []).append(found[r["product_id"]]["name"])


def _rank(e: dict[str, Any]) -> tuple[int, str]:
    order = {"active": 3, "upcoming": 2, "disabled": 1, "ended": 0}
    return order[e["state"]], e["ends_at"] or "9999"


def history(conn: sqlite3.Connection, member_id: str, limit: int = 200) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT e.*, p.name AS product FROM grant_events e JOIN products p ON p.id = e.product_id"
        " WHERE e.member_id = ? ORDER BY e.at DESC, e.id DESC LIMIT ?",
        (member_id, limit),
    )
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Access that's run out is noted in the history (it stops by itself, at its time)


def note_ended(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        "SELECT * FROM grants WHERE ends_at <= ? AND end_noted = 0 AND removed_at IS NULL", (now(),)
    ).fetchall()
    if not rows:
        return 0
    with transaction(conn):
        for r in rows:
            conn.execute("UPDATE grants SET end_noted = 1 WHERE id = ?", (r["id"],))
            note_event(conn, r["member_id"], r["product_id"], "ended", "", None, r["id"])
            _maybe_left(conn, r["member_id"], r["product_id"])
    return len(rows)


def each_account(settings: Settings) -> list[tuple[Any, sqlite3.Row]]:
    """Every active account, for the worker: (its place, its row in the main database)."""
    main = connect(settings.database_path)
    try:
        return [(p, tenancy.get(main, p.account_id)) for p in tenancy.active_places(main, settings)
                if p.database_path.exists()]  # fmt: skip
    finally:
        main.close()


def run(settings: Settings) -> None:
    for where, _ in each_account(settings):
        conn = connect(where.database_path)
        try:
            note_ended(conn)
        finally:
            conn.close()


def utc_in(**delta: float) -> str:
    return iso(datetime.now(UTC) + timedelta(**delta))


JOBS.append(Job("access", 60, run))
