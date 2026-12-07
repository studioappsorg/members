"""/api/v1/api-keys: keys for scripts and other apps (owners only)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Response
from pydantic import Field

from ..auth import SCOPES, create_key
from ..db import now, transaction
from ..deps import MainDb, OwnerKey, OwnerReadKey
from ..errors import ProblemError, not_found
from ..schemas import Strict

router = APIRouter(prefix="/api-keys", tags=["API keys"])


class KeyCreate(Strict):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    scopes: list[str] = Field(default_factory=lambda: ["read", "write"])


@router.get("", summary="API keys for this account")
def list_keys(main: MainDb, who: OwnerReadKey) -> dict[str, Any]:
    rows = main.execute(
        "SELECT id, name, prefix, scopes, created_at, last_used_at FROM api_keys"
        " WHERE account_id = ? AND revoked_at IS NULL ORDER BY created_at",
        (who.account_id,),
    ).fetchall()
    return {"data": [dict(r) | {"scopes": r["scopes"].split()} for r in rows]}


@router.post("", status_code=201, summary="Make an API key (shown once)")
def make_key(body: KeyCreate, main: MainDb, who: OwnerKey) -> dict[str, Any]:
    scopes = frozenset(body.scopes)
    if not scopes or scopes - set(SCOPES):
        raise ProblemError(422, "bad-scopes", "Unknown scopes", f"Use any of: {', '.join(SCOPES)}.")
    assert who.account_id is not None
    with transaction(main):
        key = create_key(main, who.account_id, body.name, scopes)
    return {"id": key.id, "token": key.token, "name": body.name, "scopes": sorted(scopes)}


@router.post("/{key_id}/rotate", summary="Replace an API key with a new one (same name and scopes, shown once)")
def rotate(key_id: str, main: MainDb, who: OwnerKey) -> dict[str, Any]:
    assert who.account_id is not None
    with transaction(main):
        row = main.execute(
            "SELECT name, scopes FROM api_keys WHERE id = ? AND account_id = ? AND revoked_at IS NULL",
            (key_id, who.account_id),
        ).fetchone()
        if row is None:
            raise not_found("API key", key_id)
        main.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ?", (now(), key_id))
        key = create_key(main, who.account_id, row["name"], frozenset(row["scopes"].split()))
    return {"id": key.id, "token": key.token, "name": row["name"], "scopes": row["scopes"].split()}


@router.delete("/{key_id}", status_code=204, summary="Revoke an API key")
def revoke(key_id: str, main: MainDb, who: OwnerKey) -> Response:
    with transaction(main):
        done = main.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND account_id = ? AND revoked_at IS NULL",
            (now(), key_id, who.account_id),
        ).rowcount
    if not done:
        raise not_found("API key", key_id)
    return Response(status_code=204)
