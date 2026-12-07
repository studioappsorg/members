"""/api/v1/backup and /api/v1/restore: an account's own backups, from Settings (owners)."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .. import audit, backup
from ..db import transaction
from ..deps import Db, OwnerKey, OwnerReadKey
from ..errors import ProblemError

router = APIRouter(tags=["Backups"])
LIMIT = 2 << 30  # 2 GB


@router.get("/backup", summary="Download a backup of this account", response_class=FileResponse)
def download(request: Request, who: OwnerReadKey) -> FileResponse:
    assert who.account_id is not None
    folder = Path(tempfile.mkdtemp(prefix="cs-backup-"))
    path = backup.account_archive(request.app.state.settings, who.account_id, folder)
    return FileResponse(
        path,
        media_type="application/gzip",
        filename=path.name,
        background=BackgroundTask(shutil.rmtree, folder, ignore_errors=True),
    )


@router.post("/restore", summary="Replace this account's data with a backup of it")
def restore(request: Request, conn: Db, who: OwnerKey, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    """Everything in the account goes back to how it was in the backup. What's there now is
    saved on the server first (in the backups folder), in case."""
    assert who.account_id is not None
    with tempfile.TemporaryDirectory() as work:
        target = Path(work) / "upload.tar.gz"
        size = 0
        with target.open("wb") as out:
            while chunk := file.file.read(1 << 20):
                size += len(chunk)
                if size > LIMIT:
                    raise ProblemError(
                        413, "too-big", "That file is too big", "Backups up to 2 GB can be restored here."
                    )
                out.write(chunk)
        try:
            saved = backup.restore_account(request.app.state.settings, who.account_id, target, conn)
        except backup.BackupProblem as exc:
            raise ProblemError(422, "bad-backup", "Couldn't restore that", str(exc)) from exc
    with transaction(conn):
        audit.record(
            conn, who, "account", who.account_id, "restored", {"from": file.filename or "", "saved": saved.name}
        )
    return {"ok": True, "saved_as": saved.name}
