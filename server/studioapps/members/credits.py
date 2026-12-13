"""Credits: what a class pack or membership lets a member book.

A product can give credits: a number ("10 classes"), or unlimited, of a kind ("class"). Each
purchase gives a **batch**, which lasts as long as the purchase does. A membership paid each month
gives a new batch for each paid month. Staff can give or take credits by hand, which also makes or
draws on a batch.

Every change is a **move** in a ledger, so a member can always see why they have what they have:

- **held**: one taken for a booking (`ref` names it). It comes off what's available at once.
- **used**: the class happened, or it was a late cancel or a no-show. The held one is spent.
- **returned**: cancelled in time, or staff gave it back. It's available again (if its batch
  hasn't ended).
- **given** / **taken**: staff adding or removing some.

A batch's available credits are its total plus its moves. Held credits come from the batch that
ends soonest, so nothing is wasted. An unlimited batch counts nothing, but still records holds,
so the history reads the same.

Bookings asks for holds, uses and returns through StudioHub (R3). The staff screens and the member
area show balances and history.

Copyright (c) 2026 Gavin Melhuish
MIT License; see LICENSE in the project root.
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .audit import actor_name
from .auth import Principal
from .db import now
from .errors import ProblemError
from .ids import new_id

KIND_PATTERN = r"^[a-z][a-z0-9-]{0,29}$"


class NoCredit(ProblemError):
    def __init__(self, kind: str) -> None:
        super().__init__(409, "no-credit", "No credits left", f"They have no {kind} credits to use for this.")


def _by(who: Principal | None, by: str) -> str:
    return actor_name(who) if who else by or "Members"


# ---------------------------------------------------------------------------
# Batches


def for_grant(conn: sqlite3.Connection, grant_id: str) -> str | None:
    """A new grant of a product that gives credits: its batch, lasting as long as the grant."""
    g = conn.execute(
        "SELECT g.*, p.credits, p.credit_kind, p.credits_unlimited FROM grants g JOIN products p ON p.id = g.product_id"
        " WHERE g.id = ?",
        (grant_id,),
    ).fetchone()
    if g is None or not (g["credits"] or g["credits_unlimited"]):
        return None
    return _batch(conn, g["member_id"], g["credit_kind"], None if g["credits_unlimited"] else int(g["credits"]),
                  g["product_id"], grant_id, "product", g["starts_at"], g["ends_at"])  # fmt: skip


def for_period(conn: sqlite3.Connection, grant_id: str, starts_at: str, expires_at: str) -> str | None:
    """A membership paid for another period: that period's credits. Leftovers from the last period
    end with it."""
    g = conn.execute(
        "SELECT g.*, p.credits, p.credit_kind, p.credits_unlimited FROM grants g JOIN products p ON p.id = g.product_id"
        " WHERE g.id = ?",
        (grant_id,),
    ).fetchone()
    if g is None or not (g["credits"] or g["credits_unlimited"]):
        return None
    if conn.execute(
        "SELECT 1 FROM credit_batches WHERE grant_id = ? AND starts_at = ? AND removed_at IS NULL",
        (grant_id, starts_at),
    ).fetchone():
        return None  # already given for this period (Stripe can tell us twice)
    conn.execute(
        "UPDATE credit_batches SET expires_at = ? WHERE grant_id = ? AND removed_at IS NULL"
        " AND (expires_at IS NULL OR expires_at > ?)",
        (starts_at, grant_id, starts_at),
    )
    return _batch(conn, g["member_id"], g["credit_kind"], None if g["credits_unlimited"] else int(g["credits"]),
                  g["product_id"], grant_id, "renewal", starts_at, expires_at)  # fmt: skip


def _batch(
    conn: sqlite3.Connection, member_id: str, kind: str, total: int | None, product_id: str | None,
    grant_id: str | None, source: str, starts_at: str, expires_at: str | None, note: str = "",
) -> str:  # fmt: skip
    batch_id = new_id("credit_batch")
    conn.execute(
        "INSERT INTO credit_batches (id, member_id, kind, total, product_id, grant_id, source, starts_at, expires_at,"
        " note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (batch_id, member_id, kind, total, product_id, grant_id, source, starts_at, expires_at, note, now()),
    )
    return batch_id


def grant_removed(conn: sqlite3.Connection, grant_id: str) -> None:
    """A refunded or removed purchase takes its credits with it. Holds already made stay booked;
    staff decide about those."""
    conn.execute(
        "UPDATE credit_batches SET removed_at = ? WHERE grant_id = ? AND removed_at IS NULL", (now(), grant_id)
    )


def grant_end_moved(conn: sqlite3.Connection, grant_id: str, ends_at: str | None) -> None:
    """Staff changed when a purchase ends: a pack's credits last as long (the latest batch only, for
    a membership with one batch a month)."""
    latest = conn.execute(
        "SELECT id FROM credit_batches WHERE grant_id = ? AND removed_at IS NULL ORDER BY starts_at DESC LIMIT 1",
        (grant_id,),
    ).fetchone()
    if latest is not None:
        conn.execute("UPDATE credit_batches SET expires_at = ? WHERE id = ?", (ends_at, latest["id"]))


# ---------------------------------------------------------------------------
# What someone has


def _batches(conn: sqlite3.Connection, member_id: str, kind: str | None = None) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT b.*, p.name AS product, COALESCE((SELECT SUM(m.change) FROM credit_moves m WHERE m.batch_id = b.id), 0)"
        " AS moved FROM credit_batches b LEFT JOIN products p ON p.id = b.product_id"
        " WHERE b.member_id = ? AND b.removed_at IS NULL" + (" AND b.kind = ?" if kind else "") +
        " ORDER BY COALESCE(b.expires_at, '9999'), b.starts_at",
        (member_id, kind) if kind else (member_id,),
    ).fetchall()  # fmt: skip
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "product": r["product"] or "",
            "source": r["source"],
            "total": r["total"],
            "unlimited": r["total"] is None,
            "starts_at": r["starts_at"],
            "expires_at": r["expires_at"],
            "note": r["note"],
            "left": None if r["total"] is None else max(0, int(r["total"]) + int(r["moved"])),
        }
        for r in rows
    ]


_COUNTS = (
    "SELECT ref, batch_id, member_id, MAX(detail) AS detail, SUM(action = 'held') AS h, SUM(action = 'used') AS u,"
    " SUM(action = 'returned') AS r, SUM(action = 'restored') AS s, MIN(change) AS per FROM credit_moves"
)


def _open_holds(conn: sqlite3.Connection, member_id: str) -> dict[str, int]:
    """Held credits not yet used or returned, by batch. Each hold is settled once, by a use or a
    return, so counting is enough."""
    holds: dict[str, int] = {}
    for r in conn.execute(_COUNTS + " WHERE member_id = ? AND ref != '' GROUP BY ref, batch_id", (member_id,)):
        open_ = int(r["h"]) - int(r["u"]) - int(r["r"])
        if open_ > 0:
            holds[r["batch_id"]] = holds.get(r["batch_id"], 0) + open_
    return holds


def _usable(b: dict[str, Any], at: str) -> bool:
    return b["starts_at"] <= at and (b["expires_at"] is None or b["expires_at"] > at)


def balance(conn: sqlite3.Connection, member_id: str, at: str | None = None) -> list[dict[str, Any]]:
    """What a member can use now, a line per kind: how many (or unlimited), how many are held for
    bookings, and when the soonest ones end."""
    moment = at or now()
    holds = _open_holds(conn, member_id)
    kinds: dict[str, dict[str, Any]] = {}
    for b in _batches(conn, member_id):
        k = kinds.setdefault(b["kind"], {"kind": b["kind"], "available": 0, "unlimited": False, "held": 0,
                                         "next_expiry": None, "expiring": 0, "batches": [], "total": 0})  # fmt: skip
        k["held"] += holds.get(b["id"], 0)
        if not _usable(b, moment):
            continue
        k["batches"].append(b)
        if b["unlimited"]:
            k["unlimited"] = True
            k["unlimited_until"] = max(filter(None, [k.get("unlimited_until"), b["expires_at"]]), default=None)
        else:
            k["total"] += int(b["total"])
        if not b["unlimited"] and b["left"]:
            k["available"] += b["left"]
            if b["expires_at"] and (k["next_expiry"] is None or b["expires_at"] < k["next_expiry"]):
                k["next_expiry"], k["expiring"] = b["expires_at"], b["left"]
    return [k for k in kinds.values() if k["batches"] or k["held"]]


def history(conn: sqlite3.Connection, member_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """Batches given and every move, newest first."""
    out: list[dict[str, Any]] = []
    for b in conn.execute(
        "SELECT b.*, p.name AS product FROM credit_batches b LEFT JOIN products p ON p.id = b.product_id"
        " WHERE b.member_id = ?",
        (member_id,),
    ):
        out.append({"at": b["starts_at"], "action": "removed" if b["removed_at"] else "batch", "kind": b["kind"],
                    "change": b["total"], "unlimited": b["total"] is None, "detail": b["product"] or b["note"],
                    "source": b["source"], "expires_at": b["expires_at"], "by": "", "note": b["note"], "ref": ""})  # fmt: skip
    for m in conn.execute(
        "SELECT m.*, b.kind FROM credit_moves m JOIN credit_batches b ON b.id = m.batch_id WHERE m.member_id = ?",
        (member_id,),
    ):
        out.append({"at": m["at"], "action": m["action"], "kind": m["kind"], "change": m["change"],
                    "unlimited": False, "detail": m["detail"], "source": "", "expires_at": None, "by": m["by_name"],
                    "note": m["note"], "ref": m["ref"]})  # fmt: skip
    out.sort(key=lambda e: e["at"], reverse=True)
    return out[:limit]


# ---------------------------------------------------------------------------
# Holding, using and returning


def _move(
    conn: sqlite3.Connection, batch_id: str, member_id: str, action: str, change: int, ref: str = "",
    detail: str = "", note: str = "", by: str = "Members",
) -> None:  # fmt: skip
    conn.execute(
        "INSERT INTO credit_moves (id, batch_id, member_id, action, change, ref, detail, note, by_name, at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (new_id("credit_move"), batch_id, member_id, action, change, ref, detail, note, by, now()),
    )


def _groups(conn: sqlite3.Connection, ref: str) -> list[sqlite3.Row]:
    return conn.execute(_COUNTS + " WHERE ref = ? AND action != 'given' GROUP BY batch_id", (ref,)).fetchall()


def held_for(conn: sqlite3.Connection, ref: str) -> int:
    """How many credits a booking has held and not yet used or returned."""
    return sum(max(0, int(g["h"]) - int(g["u"]) - int(g["r"])) for g in _groups(conn, ref))


def hold(
    conn: sqlite3.Connection, member_id: str, kind: str, ref: str, *, count: int = 1, at: str | None = None,
    detail: str = "", who: Principal | None = None, by: str = "",
) -> dict[str, Any]:  # fmt: skip
    """Hold `count` credits for a booking (`ref`) of something on `at` (the class's start; the
    credits must still be good then). Holding again for the same booking does nothing more.
    An unlimited batch covers any count. Raises NoCredit when there aren't enough."""
    if held_for(conn, ref):
        return {"ref": ref, "held": held_for(conn, ref), "balance": balance(conn, member_id)}
    moment = at or now()
    usable = [b for b in _batches(conn, member_id, kind) if _usable(b, moment) and _usable(b, now())]
    name = _by(who, by)
    unlimited = next((b for b in usable if b["unlimited"]), None)
    if unlimited is not None:
        for _ in range(count):
            _move(conn, unlimited["id"], member_id, "held", 0, ref, detail, by=name)
    else:
        if sum(b["left"] for b in usable) < count:
            raise NoCredit(kind)
        need = count
        for b in usable:  # soonest-ending first
            while need and b["left"]:
                _move(conn, b["id"], member_id, "held", -1, ref, detail, by=name)
                b["left"] -= 1
                need -= 1
    return {"ref": ref, "held": count, "balance": balance(conn, member_id)}


def use(conn: sqlite3.Connection, ref: str, note: str = "", who: Principal | None = None, by: str = "") -> int:
    """The booking's held credits are spent. Returns how many."""
    done = 0
    for g in _groups(conn, ref):
        for _ in range(int(g["h"]) - int(g["u"]) - int(g["r"])):
            _move(conn, g["batch_id"], g["member_id"], "used", 0, ref, g["detail"], note, _by(who, by))
            done += 1
    return done


def give_back(conn: sqlite3.Connection, ref: str, note: str = "", who: Principal | None = None, by: str = "") -> int:
    """The booking's held credits come back (cancelled in time). Returns how many."""
    done = 0
    for g in _groups(conn, ref):
        for _ in range(int(g["h"]) - int(g["u"]) - int(g["r"])):
            _move(conn, g["batch_id"], g["member_id"], "returned", -int(g["per"]), ref, g["detail"], note, _by(who, by))
            done += 1
    return done


def restore(conn: sqlite3.Connection, ref: str, note: str, who: Principal | None = None, by: str = "") -> int:
    """Staff give back credits a booking used (a late cancel they're letting off, say)."""
    done = 0
    for g in _groups(conn, ref):
        for _ in range(int(g["u"]) - int(g["s"])):
            _move(conn, g["batch_id"], g["member_id"], "restored", -int(g["per"]), ref, g["detail"], note, _by(who, by))
            done += 1
    return done


def adjust(
    conn: sqlite3.Connection, member_id: str, kind: str, change: int, note: str, who: Principal | None = None,
    expires_at: str | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Staff giving (a new batch, ending when they say) or taking (from the soonest-ending)."""
    name = _by(who, "")
    if change > 0:
        batch_id = _batch(conn, member_id, kind, change, None, None, "staff", now(), expires_at, note)
        _move(conn, batch_id, member_id, "given", 0, note=note, by=name)
    elif change < 0:
        usable = [b for b in _batches(conn, member_id, kind) if _usable(b, now()) and not b["unlimited"]]
        if sum(b["left"] for b in usable) < -change:
            raise ProblemError(409, "not-enough", "They don't have that many", "Take no more than they have left.")
        need = -change
        for b in usable:
            take = min(need, b["left"])
            if take:
                _move(conn, b["id"], member_id, "taken", -take, note=note, by=name)
                need -= take
    return {"balance": balance(conn, member_id)}


def label(kind: str, n: int | None = None) -> str:
    """The words for a kind: "class" or "classes"; other kinds as "workshop credit(s)"."""
    one = n == 1
    if kind == "class":
        return "class" if one else "classes"
    return f"{kind} credit" if one else f"{kind} credits"


def for_member(conn: sqlite3.Connection, member_id: str) -> list[dict[str, Any]]:
    """What the member area shows: a line per kind they have now."""
    lines = []
    for k in balance(conn, member_id):
        if not k["batches"]:
            continue
        lines.append({
            "unlimited": k["unlimited"], "count": k["available"],
            "what": f"{label(k['kind'])}" if k["unlimited"] else f"{label(k['kind'], k['available'])} left",
            "held": k["held"], "until": k.get("unlimited_until") if k["unlimited"] else k["next_expiry"],
            "expiring": k["expiring"], "kind": k["kind"], "total": k["total"],
            "product": next((b["product"] for b in k["batches"] if b["product"]), ""),
        })  # fmt: skip
    return lines
