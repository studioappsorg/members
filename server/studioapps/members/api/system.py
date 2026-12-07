"""/api/v1/health and /api/v1/me"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from .. import __version__
from ..deps import MainDb, ReadKey

router = APIRouter(tags=["System"])


@router.get("/health", summary="Health check")
def health(conn: MainDb) -> dict[str, Any]:
    """Unauthenticated. Used by Docker, StudioHub and uptime monitors."""
    conn.execute("SELECT 1").fetchone()
    return {"status": "ok", "app": "members", "version": __version__}


@router.get("/me", summary="Describe the caller")
def me(key: ReadKey) -> dict[str, Any]:
    return {
        "id": key.id,
        "name": key.name,
        "kind": key.kind,
        "scopes": sorted(key.scopes),
        "account_id": key.account_id,
        "role": key.role,
    }
