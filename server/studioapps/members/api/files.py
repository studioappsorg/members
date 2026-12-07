"""/api/v1/files: what members download, and the pictures in pages."""

from __future__ import annotations

import mimetypes
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from .. import access, audit, content, storage
from ..db import now, transaction
from ..deps import Db, OwnerKey, OwnerReadKey, ReadKey, WriteKey, place_of
from ..errors import ProblemError
from ..ids import new_id
from ..schemas import Strict
from .content import Title, one
from .settings import put_group

router = APIRouter(tags=["Files"])
PICTURES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class UploadIn(Strict):
    filename: Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^/\\\x00-\x1f]+$")]
    size: Annotated[int, Field(ge=1, le=storage.MAX_LOCAL)]
    content_type: Annotated[str, Field(max_length=100)] = ""
    file_id: str | None = None
    """The file this is a new version of."""
    picture: bool = False
    """A picture for a page: anyone may see it."""


class FileIn(Strict):
    title: Title


def view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    v = conn.execute("SELECT * FROM file_versions WHERE id = ?", (row["version_id"],)).fetchone()
    versions, downloads = (
        conn.execute("SELECT COUNT(*) FROM file_versions WHERE file_id = ? AND ready = 1", (row["id"],)).fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM downloads WHERE file_id = ?", (row["id"],)).fetchone()[0],
    )
    return {
        "id": row["id"], "title": row["title"], "public": bool(row["public"]), "created_at": row["created_at"],
        "filename": v["filename"] if v else "", "content_type": v["content_type"] if v else "",
        "size": v["size"] if v else 0, "updated_at": v["created_at"] if v else None, "versions": versions,
        "downloads": downloads,
    }  # fmt: skip


@router.get("/files", summary="Files")
def list_files(conn: Db, _: ReadKey, pictures: bool = False) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM files WHERE version_id IS NOT NULL AND deleted_at IS NULL AND member_id IS NULL AND public = ? ORDER BY title",
        (int(pictures),),
    ).fetchall()
    return {"data": [view(conn, r) for r in rows]}


@router.post("/files/uploads", status_code=201, summary="Start an upload")
def start_upload(body: UploadIn, request: Request, conn: Db, who: WriteKey) -> dict[str, Any]:
    """Send the file to `url` with PUT, then finish with POST /files/uploads/{id}/complete."""
    kind = body.content_type.split(";")[0].strip().lower() or mimetypes.guess_type(body.filename)[0] or ""
    if body.picture and kind not in PICTURES:
        raise ProblemError(422, "not-a-picture", "Use a PNG, JPEG, WebP or GIF picture")
    with transaction(conn):
        conn.execute("DELETE FROM file_versions WHERE ready = 0 AND created_at < ?", (access.utc_in(days=-2),))
        if body.file_id:
            file_id = one(conn, "files", "File", body.file_id)["id"]
        else:
            file_id = new_id("file")
            conn.execute(
                "INSERT INTO files (id, title, public, created_at) VALUES (?, ?, ?, ?)",
                (file_id, body.filename, int(body.picture), now()),
            )
        version_id = new_id("version")
        at = storage.new_key(conn, place_of(request), version_id)
        conn.execute(
            "INSERT INTO file_versions (id, file_id, filename, content_type, size, storage, key, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                version_id,
                file_id,
                body.filename,
                kind or "application/octet-stream",
                body.size,
                at.storage,
                at.key,
                now(),
            ),
        )
    s3 = storage.active(conn)
    if at.storage == "s3" and s3:
        url, direct = storage.presign(s3, "PUT", at.key, storage.UPLOAD_SECONDS), True
    else:
        url, direct = f"/files/uploads/{version_id}/content", False
    return {"id": version_id, "file_id": file_id, "url": url, "direct": direct}


@router.put("/files/uploads/{version_id}/content", status_code=204, summary="Send a file kept on this server")
async def send_upload(version_id: str, request: Request, conn: Db, _: WriteKey) -> Response:
    row = await run_in_threadpool(one, conn, "file_versions", "Upload", version_id)
    if row["storage"] != "local" or row["ready"]:
        raise ProblemError(409, "not-here", "That upload isn't waiting for a file here")
    path = storage.local_path(place_of(request), row["key"])
    path.parent.mkdir(parents=True, exist_ok=True)
    partial, size = path.with_name(path.name + ".partial"), 0
    try:
        with partial.open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > row["size"]:
                    raise ProblemError(413, "too-big", "The file is bigger than it said it would be")
                await run_in_threadpool(out.write, chunk)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return Response(status_code=204)


@router.post("/files/uploads/{version_id}/complete", summary="Finish an upload")
def complete_upload(version_id: str, request: Request, conn: Db, who: WriteKey) -> dict[str, Any]:
    row = one(conn, "file_versions", "Upload", version_id)
    size = storage.size_of(conn, place_of(request), storage.Stored(row["storage"], row["key"]))
    if size is None or size != row["size"]:
        raise ProblemError(409, "not-uploaded", "The file didn't arrive whole", "Try uploading it again.")
    with transaction(conn):
        conn.execute("UPDATE file_versions SET ready = 1 WHERE id = ?", (version_id,))
        conn.execute("UPDATE files SET version_id = ? WHERE id = ?", (version_id, row["file_id"]))
        audit.record(conn, who, "file", row["file_id"], "uploaded", {"filename": row["filename"]})
    return view(conn, one(conn, "files", "File", row["file_id"]))


@router.patch("/files/{file_id}", summary="Rename a file")
def rename(file_id: str, body: FileIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "files", "File", file_id)
        conn.execute("UPDATE files SET title = ? WHERE id = ?", (body.title, file_id))
    return view(conn, one(conn, "files", "File", file_id))


@router.delete("/files/{file_id}", status_code=204, summary="Delete a file and all its versions")
def delete(file_id: str, request: Request, conn: Db, who: WriteKey) -> Response:
    row = one(conn, "files", "File", file_id)
    versions = conn.execute("SELECT * FROM file_versions WHERE file_id = ?", (file_id,)).fetchall()
    for v in versions:
        storage.delete(conn, place_of(request), storage.Stored(v["storage"], v["key"]))
    with transaction(conn):
        conn.execute("UPDATE files SET deleted_at = ?, version_id = NULL WHERE id = ?", (now(), file_id))
        conn.execute("DELETE FROM file_versions WHERE file_id = ?", (file_id,))
        conn.execute("DELETE FROM unlocks WHERE kind = 'file' AND target_id = ?", (file_id,))
        conn.execute("DELETE FROM item_files WHERE file_id = ?", (file_id,))
        audit.record(conn, who, "file", file_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


@router.get("/files/{file_id}/download", summary="Download a file (staff)")
def download(file_id: str, request: Request, conn: Db, _: ReadKey) -> Response:
    from ..portal import path_base

    v = content.current_version(conn, file_id)
    if v is None:
        raise ProblemError(404, "not-found", "No such file")
    base = path_base(request.app.state.settings, place_of(request))
    return RedirectResponse(storage.link(conn, v, base), 303, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Where files are kept (owners)


class S3In(Strict):
    endpoint: str = ""
    bucket: str = ""
    region: str = "auto"
    access_key: str = ""
    secret_key: str | None = None
    """Leave out to keep the current one."""


def _merged(conn: sqlite3.Connection, body: S3In) -> storage.S3Settings:
    data = body.model_dump()
    if body.secret_key is None:
        data["secret_key"] = storage.own_settings(conn).secret_key
    try:
        return storage.S3Settings(**data)
    except ValueError as exc:
        raise ProblemError(
            422,
            "validation",
            "Those settings aren't right",
            "The endpoint looks like https://….r2.cloudflarestorage.com",
        ) from exc


def _shown(conn: sqlite3.Connection) -> dict[str, Any]:
    s = storage.own_settings(conn)
    return {
        **s.model_dump(exclude={"secret_key"}), "secret_set": bool(s.secret_key), "configured": s.configured,
        "by_server": storage.server_settings().configured and not s.configured,
    }  # fmt: skip


@router.get("/settings/files", summary="Where files are kept")
def read_s3(conn: Db, _: OwnerReadKey) -> dict[str, Any]:
    return _shown(conn)


@router.put("/settings/files", summary="Change where files are kept")
def put_s3(body: S3In, conn: Db, who: OwnerKey) -> dict[str, Any]:
    with transaction(conn):
        put_group(conn, "s3", _merged(conn, body))
        audit.record(conn, who, "settings", "files", "changed")
    return _shown(conn)


@router.post("/settings/files/test", summary="Check the file storage works")
def test_s3(body: S3In, conn: Db, _: OwnerKey) -> dict[str, Any]:
    s3 = _merged(conn, body)
    if not s3.configured:
        return {"ok": False, "message": "Fill in every box first."}
    problem = storage.test(s3)
    return {"ok": not problem, "message": problem or "It works."}
