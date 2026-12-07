"""Things made for one member: a report, say, made to order and delivered into their library.

Something else makes it (AstrologyStudio, a script) and hands it over with POST /api/v1/deliveries.
Each order is delivered once; handing over the same order again replaces the copy.

A product can have a maker: its address is sent each order as it's paid for, signed like a webhook,
and it delivers when it's ready. The copy is kept for a year (Settings can change that). The member is
warned a month before it goes, and can ask for another after; the maker is then asked to make it again.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Annotated, Any

from pydantic import Field

from . import access, billing, events, mailout, portal, storage
from .api.members import find_or_create
from .api.settings import get_group
from .config import Place, Settings
from .db import connect, now, transaction
from .errors import ProblemError
from .ids import new_id
from .schemas import Strict
from .worker import JOBS, Job

log = logging.getLogger("members.deliveries")
MOST = 50 << 20


class Keep(Strict):
    months: Annotated[int, Field(ge=0, le=120)] = 12
    """How long a copy's kept. 0: for good."""
    secret: str = ""
    """Signs what's sent to makers."""


def keep(conn: sqlite3.Connection) -> Keep:
    result: Keep = get_group(conn, "deliveries", Keep)
    return result


def _store(conn: sqlite3.Connection, where: Place, file_id: str, filename: str, kind: str, data: bytes) -> str:
    version_id = new_id("version")
    at = storage.new_key(conn, where, version_id)
    storage.put(conn, where, at, data)
    conn.execute(
        "INSERT INTO file_versions (id, file_id, filename, content_type, size, storage, key, ready, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (version_id, file_id, filename, kind, len(data), at.storage, at.key, now()),
    )
    conn.execute("UPDATE files SET version_id = ?, deleted_at = NULL WHERE id = ?", (version_id, file_id))
    return version_id


def deliver(
    conn: sqlite3.Connection, where: Place, business: str, url: str, *, order: str, email: str, name: str,
    product_id: str, title: str, filename: str, kind: str, data: bytes,
) -> dict[str, Any]:  # fmt: skip
    with transaction(conn):
        old = conn.execute("SELECT * FROM deliveries WHERE order_ref = ?", (order,)).fetchone()
        if old is not None:
            member = conn.execute("SELECT * FROM members WHERE id = ?", (old["member_id"],)).fetchone()
            if (
                member["email"] != email.lower()
                and not conn.execute("SELECT 1 FROM orders WHERE id = ?", (order,)).fetchone()
            ):
                raise ProblemError(409, "order-taken", "That order was for someone else")
            if not (old["gone_at"] or old["asked_at"]):
                return {"id": old["id"], "member_id": old["member_id"], "new": False}
            _drop(conn, where, old["file_id"])
            _store(conn, where, old["file_id"], filename, kind, data)
            conn.execute(
                "UPDATE deliveries SET made_at = ?, warned = 0, gone_at = NULL, asked_at = NULL WHERE id = ?",
                (now(), old["id"]),
            )
            delivery_id, member_id, again = old["id"], old["member_id"], True
        else:
            bought = conn.execute("SELECT id, member_id, status FROM orders WHERE id = ?", (order,)).fetchone()
            if bought is not None and bought["status"] in ("refunded", "disputed"):
                raise ProblemError(409, "refunded", "That order's been refunded")
            member_id = bought["member_id"] if bought is not None else find_or_create(conn, email, name, "delivery")[0]
            grant_id = access.give(conn, member_id, product_id, "delivery", order_id=bought["id"] if bought else None)
            file_id = new_id("file")
            conn.execute(
                "INSERT INTO files (id, title, member_id, created_at) VALUES (?, ?, ?, ?)",
                (file_id, title, member_id, now()),
            )
            _store(conn, where, file_id, filename, kind, data)
            delivery_id, again = new_id("delivery"), False
            conn.execute(
                "INSERT INTO deliveries (id, order_ref, member_id, product_id, grant_id, file_id, title, made_at, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (delivery_id, order, member_id, product_id, grant_id, file_id, title, now(), now()),
            )
        member = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
        words = f"Your new copy of {title} is in your library." if again else f"{title} is ready, and in your library."
        portal.send_link(conn, member, business, url, words, f"{title} is ready")
    return {"id": delivery_id, "member_id": member_id, "new": True}


def _drop(conn: sqlite3.Connection, where: Place, file_id: str) -> None:
    for v in conn.execute("SELECT * FROM file_versions WHERE file_id = ?", (file_id,)).fetchall():
        storage.delete(conn, where, storage.Stored(v["storage"], v["key"]))
    conn.execute("UPDATE files SET version_id = NULL WHERE id = ?", (file_id,))
    conn.execute("DELETE FROM file_versions WHERE file_id = ?", (file_id,))


LIVE = (
    "SELECT d.* FROM deliveries d JOIN grants g ON g.id = d.grant_id"
    f" WHERE d.member_id = :m AND {access.LIVE} ORDER BY d.id DESC"
)


def mine(conn: sqlite3.Connection, member_id: str) -> list[dict[str, Any]]:
    months = keep(conn).months
    out = []
    for r in conn.execute(LIVE, {"m": member_id, "now": now()}).fetchall():
        until = access.iso(billing.add_months(datetime.fromisoformat(r["made_at"]), months)) if months else None
        out.append({**dict(r), "until": until})
    return out


# ---------------------------------------------------------------------------
# Makers


def ask_maker(
    conn: sqlite3.Connection, kind: str, product: sqlite3.Row, order: str, member_id: str, ref: str, app_url: str
) -> None:
    """Call inside a transaction. kind: report.ordered, or report.wanted_again."""
    from .api.settings import put_group

    k = keep(conn)
    if not k.secret:
        k = k.model_copy(update={"secret": events.new_secret()})
        put_group(conn, "deliveries", k)
    data = {
        "order_id": order, "ref": ref, "person": events.person(conn, member_id),
        "product": {"id": product["id"], "slug": product["slug"], "name": product["name"]},
        "deliver_to": f"{app_url}api/v1/deliveries",
    }  # fmt: skip
    events.post(conn, product["maker_url"], k.secret, kind, data)


def want_again(conn: sqlite3.Connection, delivery: sqlite3.Row, app_url: str, staff: list[str]) -> None:
    """Call inside a transaction. The member wants another copy of one that's gone."""
    if delivery["asked_at"] or not delivery["gone_at"]:
        return
    conn.execute("UPDATE deliveries SET asked_at = ? WHERE id = ?", (now(), delivery["id"]))
    product = conn.execute("SELECT * FROM products WHERE id = ?", (delivery["product_id"],)).fetchone()
    if product["maker_url"]:
        ask_maker(conn, "report.wanted_again", product, delivery["order_ref"], delivery["member_id"], "", app_url)
        return
    who = events.person(conn, delivery["member_id"])
    for to in staff:
        mailout.queue(
            conn, to, f"{who['name']} would like a new copy of {delivery['title']}",
            f"The old one (order {delivery['order_ref']}) has been deleted.\n", reply_to=who["email"],
        )  # fmt: skip


# ---------------------------------------------------------------------------
# Keeping copies for so long


def tidy(conn: sqlite3.Connection, where: Place, business: str, url: str) -> None:
    months = keep(conn).months
    if not months:
        return
    for d in conn.execute("SELECT * FROM deliveries WHERE gone_at IS NULL").fetchall():
        until = access.iso(billing.add_months(datetime.fromisoformat(d["made_at"]), months))
        if until <= now():
            with transaction(conn):
                _drop(conn, where, d["file_id"])
                conn.execute("UPDATE deliveries SET gone_at = ? WHERE id = ?", (now(), d["id"]))
        elif until <= access.utc_in(days=30) and not d["warned"]:
            with transaction(conn):
                conn.execute("UPDATE deliveries SET warned = 1 WHERE id = ?", (d["id"],))
                member = conn.execute("SELECT * FROM members WHERE id = ?", (d["member_id"],)).fetchone()
                portal.send_link(
                    conn, member, business, url,
                    f"We'll delete our copy of {d['title']} on {until[:10]}. Download it before then to keep it. You can ask for"
                    " another copy after that, too.", f"Download {d['title']} to keep it",
                )  # fmt: skip


def run(settings: Settings) -> None:
    for where, row in access.each_account(settings):
        conn = connect(where.database_path)
        try:
            tidy(conn, where, row["name"] or "Members", portal.home_url(settings, where))
        except Exception:
            log.exception("Couldn't tidy %s's deliveries", where.account_id)
        finally:
            conn.close()


JOBS.append(Job("deliveries", 3600, run))
