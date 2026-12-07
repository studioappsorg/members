"""What products unlock, and whether a member may open a thing. Everything here asks access.py."""

from __future__ import annotations

import re
import sqlite3
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import access
from .db import now


def unlocking(conn: sqlite3.Connection, kind: str, target_id: str) -> set[str]:
    """The products that open something."""
    return {
        r[0] for r in conn.execute("SELECT product_id FROM unlocks WHERE kind = ? AND target_id = ?", (kind, target_id))
    }


def can_open(conn: sqlite3.Connection, member_id: str, kind: str, target_id: str) -> bool:
    return access.can_use(conn, member_id, unlocking(conn, kind, target_id))


def product_names(conn: sqlite3.Connection, ids: set[str]) -> list[str]:
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT name FROM products WHERE status = 'live' AND id IN ({marks}) ORDER BY name", list(ids))
    return [r["name"] for r in rows]


# ---------------------------------------------------------------------------
# Files


def file_products(conn: sqlite3.Connection, member_id: str, file_id: str) -> set[str]:
    """The products through which this member may have a file: it's one of theirs, it's attached to
    a page they can read, or it's a step in a lesson that's open to them."""
    mine = access.live_products(conn, member_id)
    found = unlocking(conn, "file", file_id) & mine
    for r in conn.execute(
        "SELECT DISTINCT u.product_id FROM item_files f JOIN items i ON i.id = f.item_id AND i.status = 'published'"
        " JOIN unlocks u ON u.kind = 'collection' AND u.target_id = i.collection_id WHERE f.file_id = ?",
        (file_id,),
    ):
        if r[0] in mine:
            found.add(r[0])
    for r in conn.execute(
        f"SELECT d.product_id FROM deliveries d JOIN grants g ON g.id = d.grant_id"
        f" WHERE d.file_id = :f AND d.member_id = :m AND {access.LIVE}",
        {"f": file_id, "m": member_id, "now": now()},
    ):
        found.add(r[0])
    from . import courses

    for r in conn.execute("SELECT lesson_id FROM steps WHERE file_id = ?", (file_id,)).fetchall():
        programme_id = courses.for_lesson(conn, r["lesson_id"])
        course = courses.load(conn, programme_id, member_id) if programme_id else None
        lesson = course.lesson(r["lesson_id"]) if course else None
        if programme_id and lesson is not None and lesson.open:
            found |= unlocking(conn, "programme", programme_id) & mine
    return found


def may_download(conn: sqlite3.Connection, member_id: str, file_id: str) -> str | None:
    """None if they may, or why not."""
    products = file_products(conn, member_id, file_id)
    if not products:
        return "You don't have access to this file."
    used = conn.execute(
        "SELECT COUNT(*) FROM downloads WHERE member_id = ? AND file_id = ?", (member_id, file_id)
    ).fetchone()[0]
    why = ""
    for product_id in products:
        p = conn.execute("SELECT max_downloads, download_days FROM products WHERE id = ?", (product_id,)).fetchone()
        if p["max_downloads"] and used >= p["max_downloads"]:
            why = f"This can be downloaded {p['max_downloads']} times, and you've reached that."
            continue
        if p["download_days"]:
            began = conn.execute(
                f"SELECT MAX(g.starts_at) FROM grants g WHERE g.member_id = :m AND g.product_id = :p AND {access.LIVE}",
                {"m": member_id, "p": product_id, "now": now()},
            ).fetchone()[0]
            if began < access.utc_in(days=-p["download_days"]):
                why = f"This could be downloaded for {p['download_days']} days after you got it."
                continue
        return None
    return why


def current_version(conn: sqlite3.Connection, file_id: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT v.*, f.title, f.public FROM files f JOIN file_versions v ON v.id = f.version_id"
        " WHERE f.id = ? AND f.deleted_at IS NULL",
        (file_id,),
    ).fetchone()
    return row


def human_size(size: int) -> str:
    n = float(size)
    for unit in ("bytes", "KB", "MB"):
        if n < 1000:
            return f"{n:.0f} {unit}"
        n /= 1000
    return f"{n:.1f} GB"


def file_view(v: sqlite3.Row) -> dict[str, Any]:
    ext = v["filename"].rpartition(".")[2].upper()[:5] if "." in v["filename"] else "FILE"
    return {
        "id": v["file_id"], "title": v["title"], "kind": ext, "size": human_size(v["size"]), "updated": v["created_at"],
        "pdf": v["content_type"] == "application/pdf",
    }  # fmt: skip


def files_for(conn: sqlite3.Connection, sql: str, *params: Any) -> list[dict[str, Any]]:
    rows = [current_version(conn, r[0]) for r in conn.execute(sql, params).fetchall()]
    return [file_view(v) for v in rows if v is not None]


# ---------------------------------------------------------------------------
# Videos


def embed(url: str) -> str | None:
    """The player's address for a Vimeo, YouTube or Bunny link, or None if it isn't one."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").removeprefix("www.")
    bits = [b for b in parts.path.split("/") if b]
    query = parse_qs(parts.query)
    if parts.scheme not in ("http", "https"):
        return None
    if host in ("vimeo.com", "player.vimeo.com"):
        at = next((i for i, b in enumerate(bits) if b.isdigit()), None)
        if at is None:
            return None
        code = query.get("h", [""])[0] or (bits[at + 1] if len(bits) > at + 1 else "")
        extra = f"?h={code}" if re.fullmatch(r"[0-9a-zA-Z]+", code) else ""
        return f"https://player.vimeo.com/video/{bits[at]}{extra}"
    video = ""
    if host in ("youtube.com", "m.youtube.com", "youtube-nocookie.com"):
        video = query.get("v", [""])[0] or (bits[1] if len(bits) > 1 and bits[0] in ("embed", "live", "shorts") else "")
    elif host == "youtu.be" and bits:
        video = bits[0]
    if re.fullmatch(r"[\w-]{6,20}", video):
        return f"https://www.youtube-nocookie.com/embed/{video}"
    if (
        host in ("iframe.mediadelivery.net", "player.mediadelivery.net")
        and len(bits) == 3
        and bits[0] in ("embed", "play")
    ):
        if re.fullmatch(r"\d+", bits[1]) and re.fullmatch(r"[0-9a-f-]{36}", bits[2]):
            return f"https://iframe.mediadelivery.net/embed/{bits[1]}/{bits[2]}"
    return None
