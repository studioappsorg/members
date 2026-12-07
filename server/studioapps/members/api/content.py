"""/api/v1/collections, /items and /products/{id}/unlocks: pages, and what each product opens."""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Response
from pydantic import AfterValidator, Field

from .. import audit, content
from ..db import now, transaction
from ..deps import Db, ReadKey, WriteKey
from ..errors import ProblemError, not_found
from ..ids import new_id
from ..schemas import Long, Medium, Strict
from .products import get_product

router = APIRouter(tags=["Content"])
Title = Annotated[str, Field(min_length=1, max_length=200)]


def _video(url: str) -> str:
    if url and content.embed(url) is None:
        raise ValueError("Use a Vimeo, YouTube or Bunny Stream link")
    return url


Video = Annotated[str, Field(max_length=500), AfterValidator(_video)]


class CollectionIn(Strict):
    title: Title
    summary: Medium = ""


class ItemIn(Strict):
    title: Title
    body: Long = ""
    video_url: Video = ""
    preview: bool = False
    status: Literal["draft", "published"] = "draft"
    file_ids: list[str] = []


class OrderIn(Strict):
    ids: list[str]


class Unlock(Strict):
    kind: Literal["collection", "file", "programme", "series"]
    target_id: str


class UnlocksIn(Strict):
    unlocks: Annotated[list[Unlock], Field(max_length=200)]


def one(conn: sqlite3.Connection, table: str, what: str, id_: str) -> sqlite3.Row:
    row: sqlite3.Row | None = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (id_,)).fetchone()
    if row is None:
        raise not_found(what, id_)
    return row


def reorder(conn: sqlite3.Connection, table: str, parent: str, parent_id: str, ids: list[str]) -> None:
    have = {r[0] for r in conn.execute(f"SELECT id FROM {table} WHERE {parent} = ?", (parent_id,))}
    if have != set(ids) or len(ids) != len(have):
        raise ProblemError(409, "out-of-date", "The list has changed", "Reload the page and try again.")
    for n, id_ in enumerate(ids):
        conn.execute(f"UPDATE {table} SET position = ? WHERE id = ?", (n, id_))


def next_position(conn: sqlite3.Connection, table: str, parent: str, parent_id: str) -> int:
    n: int = conn.execute(
        f"SELECT COALESCE(MAX(position), -1) + 1 FROM {table} WHERE {parent} = ?", (parent_id,)
    ).fetchone()[0]
    return n


def collection_view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    items = conn.execute(
        "SELECT id, title, preview, status FROM items WHERE collection_id = ? ORDER BY position, id", (row["id"],)
    )
    return {**dict(row), "items": [{**dict(i), "preview": bool(i["preview"])} for i in items]}


def item_view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    files = [r[0] for r in conn.execute("SELECT file_id FROM item_files WHERE item_id = ?", (row["id"],))]
    return {**dict(row), "preview": bool(row["preview"]), "file_ids": files}


@router.get("/collections", summary="Collections of pages")
def list_collections(conn: Db, _: ReadKey) -> dict[str, Any]:
    return {
        "data": [collection_view(conn, r) for r in conn.execute("SELECT * FROM collections ORDER BY title").fetchall()]
    }


@router.post("/collections", status_code=201, summary="Add a collection")
def add_collection(body: CollectionIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        id_ = new_id("collection")
        conn.execute("INSERT INTO collections VALUES (?, ?, ?, ?)", (id_, body.title, body.summary, now()))
        audit.record(conn, who, "collection", id_, "created", {"title": body.title})
    return collection_view(conn, one(conn, "collections", "Collection", id_))


@router.get("/collections/{collection_id}", summary="One collection")
def read_collection(collection_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return collection_view(conn, one(conn, "collections", "Collection", collection_id))


@router.put("/collections/{collection_id}", summary="Change a collection")
def put_collection(collection_id: str, body: CollectionIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "collections", "Collection", collection_id)
        conn.execute(
            "UPDATE collections SET title = ?, summary = ? WHERE id = ?", (body.title, body.summary, collection_id)
        )
    return collection_view(conn, one(conn, "collections", "Collection", collection_id))


@router.delete("/collections/{collection_id}", status_code=204, summary="Delete a collection and its pages")
def delete_collection(collection_id: str, conn: Db, who: WriteKey) -> Response:
    with transaction(conn):
        row = one(conn, "collections", "Collection", collection_id)
        conn.execute("DELETE FROM unlocks WHERE kind = 'collection' AND target_id = ?", (collection_id,))
        conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        audit.record(conn, who, "collection", collection_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


@router.put("/collections/{collection_id}/order", status_code=204, summary="Put a collection's pages in order")
def order_items(collection_id: str, body: OrderIn, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        reorder(conn, "items", "collection_id", collection_id, body.ids)
    return Response(status_code=204)


def _save_files(conn: sqlite3.Connection, item_id: str, ids: list[str]) -> None:
    conn.execute("DELETE FROM item_files WHERE item_id = ?", (item_id,))
    for f in dict.fromkeys(ids):
        one(conn, "files", "File", f)
        conn.execute("INSERT INTO item_files VALUES (?, ?)", (item_id, f))


@router.post("/collections/{collection_id}/items", status_code=201, summary="Add a page")
def add_item(collection_id: str, body: ItemIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "collections", "Collection", collection_id)
        id_ = new_id("item")
        conn.execute(
            "INSERT INTO items (id, collection_id, title, body, video_url, preview, status, position, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (id_, collection_id, body.title, body.body, body.video_url, body.preview, body.status,
             next_position(conn, "items", "collection_id", collection_id), now()),
        )  # fmt: skip
        _save_files(conn, id_, body.file_ids)
    return item_view(conn, one(conn, "items", "Page", id_))


@router.get("/items/{item_id}", summary="One page")
def read_item(item_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return item_view(conn, one(conn, "items", "Page", item_id))


@router.put("/items/{item_id}", summary="Change a page")
def put_item(item_id: str, body: ItemIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "items", "Page", item_id)
        conn.execute(
            "UPDATE items SET title = ?, body = ?, video_url = ?, preview = ?, status = ?, updated_at = ? WHERE id = ?",
            (body.title, body.body, body.video_url, body.preview, body.status, now(), item_id),
        )
        _save_files(conn, item_id, body.file_ids)
    return item_view(conn, one(conn, "items", "Page", item_id))


@router.delete("/items/{item_id}", status_code=204, summary="Delete a page")
def delete_item(item_id: str, conn: Db, who: WriteKey) -> Response:
    with transaction(conn):
        row = one(conn, "items", "Page", item_id)
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        audit.record(conn, who, "item", item_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# What a product opens

_TABLES = {"collection": "collections", "file": "files", "programme": "programmes", "series": "series"}


@router.get("/products/{product_id}/unlocks", summary="What a product opens")
def read_unlocks(product_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    get_product(conn, product_id)
    rows = conn.execute(
        "SELECT kind, target_id FROM unlocks WHERE product_id = ? ORDER BY position", (product_id,)
    ).fetchall()
    data = []
    for r in rows:
        row = conn.execute(f"SELECT title FROM {_TABLES[r['kind']]} WHERE id = ?", (r["target_id"],)).fetchone()
        if row is not None:
            data.append({**dict(r), "title": row["title"]})
    return {"data": data}


@router.put("/products/{product_id}/unlocks", summary="Change what a product opens")
def put_unlocks(product_id: str, body: UnlocksIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        get_product(conn, product_id)
        conn.execute("DELETE FROM unlocks WHERE product_id = ?", (product_id,))
        for n, u in enumerate(body.unlocks):
            one(conn, _TABLES[u.kind], u.kind.capitalize(), u.target_id)
            conn.execute("INSERT OR IGNORE INTO unlocks VALUES (?, ?, ?, ?)", (product_id, u.kind, u.target_id, n))
        audit.record(conn, who, "product", product_id, "contents changed")
    return read_unlocks(product_id, conn, who)
