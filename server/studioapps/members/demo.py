"""The Demo module's sample business (StudioHub README "Demo accounts"; the format is
studioappsorg/demo docs/formats/members.md, format 1).

StudioHub calls `GET /_studio/accounts/{a}/demo` (is the account empty?) and
`POST /_studio/accounts/{a}/demo/load`. Loading writes straight to the account's database in one
transaction, with the dates it's given: products and prices, the collections their purchases open
(with each download made into a PDF), the members, their paid orders and the access each gave, and
who downloaded what. Nothing is emailed or reported, because what it loads is the past.

The sample members can sign in with a published code (`demo_signin_code` in settings), since the
emailed one would go to the demo's mail sink. Only members the demo loaded can use it.
"""

from __future__ import annotations

import html
import io
import json
import re
import sqlite3
from typing import Any
from xml.sax.saxutils import escape

from . import credits, storage
from .config import Place
from .db import now
from .ids import new_id

FORMAT = 1
SOURCE = "demo"
CODE_KEY = "demo_signin_code"

DATA_TABLES = (
    # Children before parents. Settings (but the code), users and the business's setup stay.
    "credit_moves", "credit_batches", "downloads", "item_files", "file_versions", "files", "items", "unlocks", "collections", "grant_events", "grants",
    "orders", "subscriptions", "member_codes", "member_links", "member_sessions", "certificates", "attendance",
    "step_done", "lesson_seen", "questions", "dismissals", "members", "includes", "prices", "products",
    "hub_events", "hub_actions", "outgoing", "mail_queue", "audit_log",
)  # fmt: skip


class DemoError(ValueError):
    """The document can't be loaded; the message says why."""


def is_empty(conn: sqlite3.Connection) -> bool:
    for table in ("members", "products", "collections", "orders"):
        if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            return False
    return True


def clear(conn: sqlite3.Connection, where: Place) -> None:
    """Empty the account's records, for a reset. Call inside a transaction. Local files go too."""
    for row in conn.execute("SELECT storage, key FROM file_versions").fetchall():
        if row["storage"] == "local":
            path = storage.local_path(where, row["key"])
            path.unlink(missing_ok=True)
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table in DATA_TABLES:
        if table in have:
            conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM settings WHERE key = ?", (CODE_KEY,))


def signin_code(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (CODE_KEY,)).fetchone()
    return str(json.loads(row["value"])) if row else None


def is_demo_member(conn: sqlite3.Connection, member_id: str) -> bool:
    row = conn.execute("SELECT source FROM members WHERE id = ?", (member_id,)).fetchone()
    return row is not None and row["source"] == SOURCE


def _ms(moment: str | None) -> str | None:
    """The format's `…:00Z` as Members stores moments (milliseconds)."""
    if not moment:
        return None
    return moment[:-1] + ".000Z" if moment.endswith("Z") and "." not in moment else moment


# ---------------------------------------------------------------------------
# A download's PDF, from its Markdown


def _inline(text: str) -> str:
    text = escape(html.unescape(text))
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)


def pdf(title: str, markdown: str) -> bytes:
    """A plain, readable A4 PDF: headings, paragraphs and bullet lists."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, title=title, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm)  # fmt: skip
    story: list[Any] = []
    bullets: list[Any] = []

    def flush() -> None:
        if bullets:
            story.append(ListFlowable(list(bullets), bulletType="bullet", leftIndent=12))
            bullets.clear()

    for block in re.split(r"\n\s*\n", markdown.strip()):
        lines = [line.rstrip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if all(line.lstrip().startswith("- ") for line in lines):
            bullets.extend(ListItem(Paragraph(_inline(line.lstrip()[2:]), styles["BodyText"])) for line in lines)
            continue
        flush()
        first = lines[0]
        if first.startswith("### "):
            story.append(Paragraph(_inline(first[4:]), styles["Heading3"]))
            rest = lines[1:]
        elif first.startswith("## "):
            story.append(Paragraph(_inline(first[3:]), styles["Heading2"]))
            rest = lines[1:]
        elif first.startswith("# "):
            story.append(Paragraph(_inline(first[2:]), styles["Title"]))
            rest = lines[1:]
        else:
            rest = lines
        if rest:
            if all(line.lstrip().startswith("- ") for line in rest):
                bullets.extend(ListItem(Paragraph(_inline(r.lstrip()[2:]), styles["BodyText"])) for r in rest)
            else:
                story.append(Paragraph(_inline(" ".join(rest)), styles["BodyText"]))
        story.append(Spacer(1, 3))
    flush()
    doc.build(story)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Loading


def load(conn: sqlite3.Connection, where: Place, doc: dict[str, Any]) -> dict[str, Any]:
    """Load the document. Call inside a transaction. Returns {ids, counts, warnings}."""
    if doc.get("format") != FORMAT:
        raise DemoError(f"Members loads format {FORMAT}, not {doc.get('format')}")
    records: dict[str, Any] = doc.get("records") or {}
    currency = str((doc.get("business") or {}).get("currency") or "AUD")
    stamp = now()
    ids: dict[str, str] = {}
    warnings: list[str] = []
    counts: dict[str, int] = {}
    access_days: dict[str, int | None] = {}

    from . import business
    from .api.settings import put_group

    types = [t for t in records.get("business_types", []) if t in business.WORDS]
    if types:
        put_group(conn, "business", business.Business(types=types))

    for n, p in enumerate(records.get("products", [])):
        product_id = new_id("product")
        conn.execute(
            "INSERT INTO products (id, name, slug, type, template, summary, description, status, credits,"
            " credits_unlimited, credit_kind, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'live', ?, ?, ?, ?, ?)",
            (product_id, p["name"], p["slug"], p.get("type", "membership"),
             p.get("template", "") if p.get("template", "") in business.TEMPLATE_KEYS else "", p.get("summary", ""),
             p.get("description", ""), int(p["credits"]) if p.get("credits") else None,
             int(bool(p.get("credits_unlimited"))), str(p.get("credit_kind") or "class"), stamp, stamp),
        )  # fmt: skip
        price = p.get("price") or {"kind": "free"}
        conn.execute(
            "INSERT INTO prices (id, product_id, kind, label, amount, currency, access_days, position, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (new_id("price"), product_id, price.get("kind", "one_off"), price.get("label", ""),
             int(price.get("amount", 0)), currency, price.get("access_days"), n, stamp),
        )  # fmt: skip
        access_days[p["key"]] = price.get("access_days")
        ids[p["key"]] = product_id
    counts["products"] = len(records.get("products", []))

    files = 0
    for c in records.get("collections", []):
        collection_id = new_id("collection")
        conn.execute(
            "INSERT INTO collections (id, title, summary, created_at) VALUES (?, ?, ?, ?)",
            (collection_id, c["title"], c.get("summary", ""), stamp),
        )
        ids[c["key"]] = collection_id
        for position, product in enumerate(c.get("unlocked_by", [])):
            if product not in ids:
                warnings.append(f"No product {product!r} to unlock {c['key']}")
                continue
            conn.execute(
                "INSERT INTO unlocks (product_id, kind, target_id, position) VALUES (?, 'collection', ?, ?)",
                (ids[product], collection_id, position),
            )
        for position, item in enumerate(c.get("items", [])):
            item_id = new_id("item")
            conn.execute(
                "INSERT INTO items (id, collection_id, title, body, preview, status, position, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 'published', ?, ?)",
                (item_id, collection_id, item["title"], item.get("body", ""), int(bool(item.get("preview"))),
                 position, stamp),
            )  # fmt: skip
            ids[item["key"]] = item_id
            for f in item.get("files", []):
                file_id, version_id = new_id("file"), new_id("version")
                data = pdf(f["title"], f.get("markdown", ""))
                at = storage.new_key(conn, where, version_id)
                storage.put(conn, where, at, data)
                conn.execute(
                    "INSERT INTO files (id, title, version_id, created_at) VALUES (?, ?, ?, ?)",
                    (file_id, f["title"], version_id, stamp),
                )
                conn.execute(
                    "INSERT INTO file_versions (id, file_id, filename, content_type, size, storage, key, ready,"
                    " created_at) VALUES (?, ?, ?, 'application/pdf', ?, ?, ?, 1, ?)",
                    (version_id, file_id, f["filename"], len(data), at.storage, at.key, stamp),
                )
                conn.execute("INSERT INTO item_files (item_id, file_id) VALUES (?, ?)", (item_id, file_id))
                ids[f["key"]] = file_id
                files += 1
    counts["collections"] = len(records.get("collections", []))
    counts["files"] = files

    for m in records.get("members", []):
        member_id = new_id("member")
        conn.execute(
            "INSERT INTO members (id, email, name, timezone, source, notes, created_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (member_id, m["email"].strip().lower(), m.get("name", ""), m.get("timezone", ""), SOURCE,
             m.get("notes", ""), _ms(m["created_at"]) or stamp, _ms(m.get("last_seen_at"))),
        )  # fmt: skip
        ids[m["key"]] = member_id
    counts["members"] = len(records.get("members", []))

    names = {p["key"]: p["name"] for p in records.get("products", [])}
    batches: dict[str, str] = {}
    for o in records.get("orders", []):
        buyer, bought = ids.get(o["member"]), ids.get(o["product"])
        if buyer is None or bought is None:
            warnings.append(f"Skipped order {o['key']}: no member or product")
            continue
        order_id, grant_id = new_id("order"), new_id("grant")
        paid = _ms(o["paid_at"]) or stamp
        ends = _ms(o.get("ends_at"))
        price = conn.execute("SELECT id FROM prices WHERE product_id = ? LIMIT 1", (bought,)).fetchone()
        conn.execute(
            "INSERT INTO orders (id, member_id, product_id, price_id, amount, currency, status, stripe_ref,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, 'paid', ?, ?)",
            (order_id, buyer, bought, price["id"], int(o["amount"]), currency, f"demo_{o['key']}", paid),
        )  # fmt: skip
        ended = ends is not None and ends <= stamp
        conn.execute(
            "INSERT INTO grants (id, member_id, product_id, source, starts_at, ends_at, order_id, note, end_noted,"
            " created_at) VALUES (?, ?, ?, 'stripe', ?, ?, ?, ?, ?, ?)",
            (grant_id, buyer, bought, paid, ends, order_id, "Renewal" if o.get("renewal") else "",
             int(ended), paid),
        )  # fmt: skip
        batch = credits.for_grant(conn, grant_id)
        if batch is not None:
            batches[o["key"]] = batch
        what = f"Bought the {names.get(o['product'], 'pack')}" + (" (a renewal)" if o.get("renewal") else "")
        conn.execute(
            "INSERT INTO grant_events (id, grant_id, member_id, product_id, action, detail, by_name, at)"
            " VALUES (?, ?, ?, ?, 'given', ?, '', ?)",
            (new_id("grant_event"), grant_id, buyer, bought, what, paid),
        )
        if ended:
            conn.execute(
                "INSERT INTO grant_events (id, grant_id, member_id, product_id, action, detail, by_name, at)"
                " VALUES (?, ?, ?, ?, 'ended', '', '', ?)",
                (new_id("grant_event"), grant_id, buyer, bought, ends),
            )
        ids[o["key"]] = order_id
    counts["orders"] = len(records.get("orders", []))
    counts["class_bookings"] = _classes(conn, records, ids, batches, warnings)

    downloaded = 0
    for d in records.get("downloads", []):
        reader, fetched = ids.get(d["member"]), ids.get(d["file"])
        if reader is None or fetched is None:
            continue
        version = conn.execute("SELECT version_id FROM files WHERE id = ?", (fetched,)).fetchone()["version_id"]
        conn.execute(
            "INSERT INTO downloads (member_id, file_id, version_id, at) VALUES (?, ?, ?, ?)",
            (reader, fetched, version, _ms(d["at"]) or stamp),
        )
        downloaded += 1
    counts["downloads"] = downloaded

    code = str(records.get("signin_code") or "")
    if code:
        if not re.fullmatch(r"\d{6}", code):
            raise DemoError("The sign-in code must be 6 digits")
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (CODE_KEY, json.dumps(code), stamp),
        )
    return {"ids": ids, "counts": counts, "warnings": warnings[:50]}


def _move(conn: sqlite3.Connection, batch: str, member: str, action: str, change: int, ref: str, detail: str,
          at: str, by: str = "Bookings") -> None:  # fmt: skip
    conn.execute(
        "INSERT INTO credit_moves (id, batch_id, member_id, action, change, ref, detail, by_name, at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (new_id("credit_move"), batch, member, action, change, ref, detail, by, at),
    )


def _classes(
    conn: sqlite3.Connection, records: dict[str, Any], ids: dict[str, str], batches: dict[str, str],
    warnings: list[str],
) -> int:  # fmt: skip
    """The classes each pack has paid for: Bookings' places (by `ref`, the same as Bookings'
    `credit_ref`) held, used or given back, and, for each order, any classes used before the
    bookings in the sample (`used` on the order counts them all)."""
    spent: dict[str, int] = {}
    made = 0
    for b in records.get("class_bookings", []):
        member, batch = ids.get(b["member"]), batches.get(b.get("order") or "")
        if member is not None and batch is None:  # unlimited: the batch that covers the class
            row = conn.execute(
                "SELECT id FROM credit_batches WHERE member_id = ? AND total IS NULL AND removed_at IS NULL"
                " AND starts_at <= ? AND (expires_at IS NULL OR expires_at > ?) ORDER BY starts_at LIMIT 1",
                (member, _ms(b["at"]), _ms(b["at"])),
            ).fetchone()
            batch = row["id"] if row else None
        if member is None or batch is None:
            warnings.append(f"Skipped class booking {b['ref']}: no member or pack")
            continue
        unlimited = conn.execute("SELECT total IS NULL FROM credit_batches WHERE id = ?", (batch,)).fetchone()[0]
        each = 0 if unlimited else -1
        booked = _ms(b.get("booked_at")) or _ms(b["at"]) or now()
        _move(conn, batch, member, "held", each, b["ref"], b.get("detail", ""), booked)
        if b["state"] == "used":
            _move(conn, batch, member, "used", 0, b["ref"], b.get("detail", ""), _ms(b["at"]) or booked)
        elif b["state"] == "returned":
            _move(conn, batch, member, "returned", -each, b["ref"], b.get("detail", ""),
                  _ms(b.get("settled_at")) or booked)  # fmt: skip
        if not unlimited and b["state"] != "returned":
            spent[b.get("order") or ""] = spent.get(b.get("order") or "", 0) + 1
        made += 1
    for o in records.get("orders", []):
        batch, member = batches.get(o["key"]), ids.get(o["member"])
        earlier = int(o.get("used") or 0) - spent.get(o["key"], 0)
        if batch is None or member is None or earlier <= 0:
            continue
        paid = _ms(o["paid_at"]) or now()
        ref = f"demo-earlier-{o['key']}"
        for _ in range(earlier):
            _move(conn, batch, member, "held", -1, ref, "Classes before these weeks", paid)
            _move(conn, batch, member, "used", 0, ref, "Classes before these weeks", paid)
    return made
