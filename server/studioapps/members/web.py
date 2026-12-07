"""Serves the built web app (`web/dist`) from the same server as the API.

Any path that isn't an API address and isn't a file in the build gets `index.html`, so the
app's own routes (/members/…) work on reload and from bookmarks. The page is told where the
app lives (its base path, "/" or "/members/"), so it works standalone and beside StudioHub.
Behind StudioHub the page also loads the hub's bar, /_hub/bar.js.
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import re

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings

router = APIRouter(include_in_schema=False)
_RESERVED = ("api/", "a/", "my/")

_NOT_BUILT = """<!doctype html><meta charset="utf-8"><title>Members</title>
<p style="font:16px system-ui;margin:3em">The Members API is running, but the web app hasn't been built.
Run <code>npm run build</code> in <code>web/</code>, or use the Docker image.</p>"""


def _index(settings: Settings) -> Response:
    index = settings.web_dir / "index.html"
    if not index.is_file():
        return HTMLResponse(_NOT_BUILT)
    base = html.escape(settings.base_path, quote=True)
    page = index.read_text(encoding="utf-8").replace("%BASE%", base)
    if settings.hub:
        # StudioHub's bar (switching apps, search, signing out), served by the hub on this host.
        page = page.replace("</head>", '  <script src="/_hub/bar.js" defer></script>\n</head>', 1)
    return HTMLResponse(page, headers={"Cache-Control": "no-cache", "Content-Security-Policy": _policy(page, settings)})


# Big files go from the browser straight to the business's file storage (storage.py).
UPLOADS = os.environ.get(
    "MEMBERS_UPLOAD_HOSTS", "https://*.r2.cloudflarestorage.com https://*.amazonaws.com https://*.backblazeb2.com"
)
_INLINE = re.compile(r"<script>(.*?)</script>", re.S)


def _policy(page: str, settings: Settings) -> str:
    """Only the app's own files run, plus the small start-up script in the page (by its hash):
    an injected <script> or event handler can't."""
    hashes = " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(m.encode()).digest()).decode() + "'" for m in _INLINE.findall(page)
    )
    return (
        f"default-src 'self'; font-src 'self' data:; script-src 'self' {hashes}; style-src 'self' 'unsafe-inline';"
        f" img-src 'self' data: blob: https:;"
        f" connect-src 'self' {UPLOADS}; object-src 'none'; base-uri 'self'; form-action 'self';"
        f" frame-ancestors {settings.frame_ancestors}"
    )


@router.get("/{path:path}")
def web_app(path: str, request: Request) -> Response:
    if path.startswith(_RESERVED):
        raise StarletteHTTPException(404)  # answered as problem JSON like any other API 404
    settings: Settings = request.app.state.settings
    root = settings.web_dir
    candidate = (root / path).resolve()
    if path and path != "index.html" and candidate.is_file() and candidate.is_relative_to(root.resolve()):
        return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
    return _index(settings)
