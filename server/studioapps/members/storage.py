"""Where files are kept: an S3-compatible service (Cloudflare R2 by default), or this server's disk.

Files on R2 go straight between it and the browser, through links that work for 15 minutes, so big
uploads and downloads never pass through this server. The links are signed here (AWS Signature
Version 4, which R2 and the others share). Without R2 set up, files are in the account's own folder
and the links are Members' own, signed with a key made for the account.

A business's own R2 settings are in Settings > Files. On the hosted service they can come from the
server instead (MEMBERS_S3_*), with each account's files under its own id.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit

import httpx
from pydantic import Field

from .api.settings import get_group
from .config import Place
from .db import now
from .errors import ProblemError
from .schemas import Strict

LINK_SECONDS = 15 * 60
UPLOAD_SECONDS = 6 * 3600
MAX_LOCAL = 5 << 30

# Tests replace this to talk to a pretend S3.
transport: httpx.BaseTransport | None = None


class S3Settings(Strict):
    endpoint: Annotated[str, Field(max_length=300, pattern=r"^(https://[^\s/]+)?/?$")] = ""
    bucket: Annotated[str, Field(max_length=100, pattern=r"^[A-Za-z0-9._-]*$")] = ""
    region: Annotated[str, Field(max_length=40, pattern=r"^[a-z0-9-]*$")] = "auto"
    access_key: Annotated[str, Field(max_length=200)] = ""
    secret_key: Annotated[str, Field(max_length=200)] = ""

    @property
    def configured(self) -> bool:
        return bool(self.endpoint and self.bucket and self.access_key and self.secret_key)


def own_settings(conn: sqlite3.Connection) -> S3Settings:
    result: S3Settings = get_group(conn, "s3", S3Settings)
    return result


def server_settings() -> S3Settings:
    e = os.environ.get
    return S3Settings(
        endpoint=e("MEMBERS_S3_ENDPOINT", ""), bucket=e("MEMBERS_S3_BUCKET", ""),
        region=e("MEMBERS_S3_REGION", "auto"), access_key=e("MEMBERS_S3_ACCESS_KEY", ""),
        secret_key=e("MEMBERS_S3_SECRET_KEY", ""),
    )  # fmt: skip


def active(conn: sqlite3.Connection) -> S3Settings | None:
    """The S3 settings in use, or None for this server's disk."""
    for found in (own_settings(conn), server_settings()):
        if found.configured:
            return found
    return None


# ---------------------------------------------------------------------------
# S3: signed links


def presign(
    s3: S3Settings, method: str, key: str, seconds: int, params: dict[str, str] | None = None,
    moment: datetime | None = None,
) -> str:  # fmt: skip
    at = moment or datetime.now(UTC)
    stamp, day = at.strftime("%Y%m%dT%H%M%SZ"), at.strftime("%Y%m%d")
    endpoint = s3.endpoint.rstrip("/")
    host = urlsplit(endpoint).netloc
    path = quote(f"/{s3.bucket}/{key}", safe="/~")
    scope = f"{day}/{s3.region}/s3/aws4_request"
    query = {
        **(params or {}),
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{s3.access_key}/{scope}",
        "X-Amz-Date": stamp,
        "X-Amz-Expires": str(seconds),
        "X-Amz-SignedHeaders": "host",
    }
    qs = "&".join(f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in sorted(query.items()))
    canonical = f"{method}\n{path}\n{qs}\nhost:{host}\n\nhost\nUNSIGNED-PAYLOAD"
    to_sign = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    k = f"AWS4{s3.secret_key}".encode()
    for part in (day, s3.region, "s3", "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return f"{endpoint}{path}?{qs}&X-Amz-Signature={signature}"


def _call(s3: S3Settings, method: str, key: str, body: bytes | None = None) -> httpx.Response:
    try:
        with httpx.Client(transport=transport, timeout=20) as client:
            return client.request(method, presign(s3, method, key, 300), content=body)
    except httpx.HTTPError as exc:
        # Never the address: it's signed.
        raise ProblemError(502, "storage", "Couldn't reach the file storage", type(exc).__name__) from None


def test(s3: S3Settings) -> str:
    """Write, read and delete a small file. '' if that works, or what went wrong."""
    key = f"members-test-{secrets.token_hex(6)}.txt"
    try:
        for method, body, fine in (("PUT", b"Members", (200,)), ("HEAD", None, (200,)), ("DELETE", None, (200, 204))):
            r = _call(s3, method, key, body)
            if r.status_code not in fine:
                said = re.search(r"<Message>([^<]*)", r.text)
                return f"{method} was refused ({r.status_code}{': ' + said.group(1) if said else ''})"
    except ProblemError as exc:
        return f"{exc.title} ({exc.detail})"
    return ""


# ---------------------------------------------------------------------------
# One stored object, wherever it is


@dataclass(frozen=True)
class Stored:
    storage: str
    key: str


def local_path(where: Place, key: str) -> Path:
    path = (where.folder / "files" / key).resolve()
    if not path.is_relative_to((where.folder / "files").resolve()):
        raise ProblemError(404, "not-found", "No such file")
    return path


def new_key(conn: sqlite3.Connection, where: Place, version_id: str) -> Stored:
    return Stored("s3" if active(conn) else "local", f"{where.account_id}/{version_id}")


def size_of(conn: sqlite3.Connection, where: Place, at: Stored) -> int | None:
    """How big it is, or None if it isn't there."""
    if at.storage == "local":
        path = local_path(where, at.key)
        return path.stat().st_size if path.is_file() else None
    r = _call(_s3(conn), "HEAD", at.key)
    return int(r.headers.get("content-length", 0)) if r.status_code == 200 else None


def put(conn: sqlite3.Connection, where: Place, at: Stored, data: bytes) -> None:
    if at.storage == "local":
        path = local_path(where, at.key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    elif (r := _call(_s3(conn), "PUT", at.key, data)).status_code != 200:
        raise ProblemError(502, "storage", "The file storage refused the file", str(r.status_code))


def read(conn: sqlite3.Connection, where: Place, at: Stored) -> bytes:
    if at.storage == "local":
        return local_path(where, at.key).read_bytes()
    r = _call(_s3(conn), "GET", at.key)
    if r.status_code != 200:
        raise ProblemError(502, "storage", "The file storage wouldn't give the file", str(r.status_code))
    return r.content


def delete(conn: sqlite3.Connection, where: Place, at: Stored) -> None:
    if at.storage == "local":
        local_path(where, at.key).unlink(missing_ok=True)
    elif (r := _call(_s3(conn), "DELETE", at.key)).status_code not in (200, 204, 404):
        raise ProblemError(502, "storage", "The file storage wouldn't delete the file", str(r.status_code))


def _s3(conn: sqlite3.Connection) -> S3Settings:
    found = active(conn)
    if found is None:
        raise ProblemError(409, "storage", "The file storage isn't set up", "Its settings have been removed.")
    return found


INLINE = {"application/pdf", "image/png", "image/jpeg", "image/webp", "image/gif"}


def disposition(filename: str, inline: bool) -> str:
    plain = re.sub(r"[^A-Za-z0-9 ._()-]", "_", filename)
    return f"{'inline' if inline else 'attachment'}; filename=\"{plain}\"; filename*=UTF-8''{quote(filename, safe='')}"


def link(conn: sqlite3.Connection, version: sqlite3.Row, base: str, inline: bool = False) -> str:
    """Where to get it, for the next 15 minutes. `base` is the member area's path."""
    inline = inline and version["content_type"] in INLINE
    if version["storage"] == "s3":
        return presign(
            _s3(conn), "GET", version["key"], LINK_SECONDS,
            {"response-content-disposition": disposition(version["filename"], inline),
             "response-content-type": version["content_type"]},
        )  # fmt: skip
    body = f"{version['id']}.{int(time.time()) + LINK_SECONDS}.{int(inline)}"
    return f"{base}/f/{body}.{_sign(conn, body)}"


def check_link(conn: sqlite3.Connection, token: str) -> tuple[str, bool] | None:
    """(version id, inline) for a link of Members' own that's good."""
    body, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature.encode(), _sign(conn, body).encode()):
        return None
    version_id, expires, inline = body.split(".")
    return (version_id, inline == "1") if int(expires) > time.time() else None


def _sign(conn: sqlite3.Connection, body: str) -> str:
    return base64.urlsafe_b64encode(hmac.new(secret(conn), body.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def secret(conn: sqlite3.Connection) -> bytes:
    """The account's own key for signing its links."""
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES ('link_key', ?, ?) ON CONFLICT (key) DO NOTHING",
        (f'"{secrets.token_hex(32)}"', now()),
    )
    value: str = conn.execute("SELECT value FROM settings WHERE key = 'link_key'").fetchone()[0]
    return bytes.fromhex(value.strip('"'))
