"""The member area as an app: installable on a phone or computer (a progressive web app).

Each business's member area is its own app, with its name, colour and icon: a web app manifest,
icons drawn in its accent colour, and a small service worker that keeps the pages' look (styles,
script, icons) for quick starts and shows the last home page, or an "offline" page, without a
connection. Pages are only kept while someone is signed in: the sign-in page clears them.

Copyright (c) 2026 Gavin Melhuish
MIT License; see LICENSE in the project root.
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import json
import struct
import zlib
from html import escape

from fastapi.responses import HTMLResponse, Response

from . import C, routes

SIZES = (180, 192, 512)


def _rgb(accent: str) -> tuple[int, int, int]:
    value = accent.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def png_icon(accent: str, size: int) -> bytes:
    """A square in the accent colour with a white ring: works as a home-screen icon at any size,
    and inside a maskable icon's safe zone."""
    r, g, b = _rgb(accent)
    centre, outer, inner = (size - 1) / 2, size * 0.26, size * 0.17
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - centre) ** 2 + (y - centre) ** 2) ** 0.5
            # Soft edges: blend over a pixel's width.
            ring = max(0.0, min(1.0, outer + 0.5 - d)) - max(0.0, min(1.0, inner + 0.5 - d))
            row += bytes(round(c + (255 - c) * ring) for c in (r, g, b))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + chunk(b"IEND", b"")
    )


CACHE = {"Cache-Control": "public, max-age=3600"}


@routes.get("/manifest.webmanifest")
def manifest(ctx: C) -> Response:
    name = ctx.business
    body = {
        "name": name,
        "short_name": name if len(name) <= 12 else name.split(" ")[0][:12],
        "start_url": f"{ctx.base}/",
        "scope": f"{ctx.base}/",
        "id": f"{ctx.base}/",
        "display": "standalone",
        "background_color": "#f6f2ea",
        "theme_color": ctx.look.accent,
        "icons": [
            {"src": f"{ctx.base}/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
            *(
                {"src": f"{ctx.base}/icon-{s}.png", "sizes": f"{s}x{s}", "type": "image/png", "purpose": "any maskable"}
                for s in SIZES
                if s != 180
            ),
        ],
    }
    return Response(json.dumps(body), media_type="application/manifest+json", headers=CACHE)


@routes.get("/icon.svg")
def icon_svg(ctx: C) -> Response:
    letter = escape((ctx.business.strip()[:1] or "M").upper())
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="14" fill="{ctx.look.accent}"/>'
        '<text x="32" y="43" text-anchor="middle" font-family="system-ui, -apple-system, Segoe UI, sans-serif"'
        f' font-size="30" font-weight="700" fill="#fff">{letter}</text></svg>'
    )
    return Response(svg, media_type="image/svg+xml", headers=CACHE)


@routes.get("/icon-{size}.png")
def icon_png(ctx: C, size: int) -> Response:
    if size not in SIZES:
        return Response(status_code=404)
    return Response(png_icon(ctx.look.accent, size), media_type="image/png", headers=CACHE)


WORKER = """// The member area's service worker: quick starts, and something to see without a connection.
const KEEP = 'members-2';
const BASE = self.location.pathname.replace(/\\/sw\\.js$/, '');
const SHELL = [BASE + '/static/portal.css', BASE + '/static/portal.js', BASE + '/static/look.js', BASE + '/icon.svg', BASE + '/offline'];
const PAGES = [BASE + '/', BASE + '/book', BASE + '/library'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(KEEP).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== KEEP).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('message', (e) => {
  if (e.data === 'forget') e.waitUntil(caches.open(KEEP).then((c) => Promise.all(PAGES.map((p) => c.delete(p)))));
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || !url.pathname.startsWith(BASE + '/')) return;
  if (url.pathname.startsWith(BASE + '/static/') || url.pathname.startsWith(BASE + '/icon')) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request)));
    return;
  }
  if (e.request.mode !== 'navigate') return;
  e.respondWith(fetch(e.request).then((page) => {
    if (page.ok && PAGES.includes(url.pathname) && !page.redirected) {
      const copy = page.clone();
      caches.open(KEEP).then((c) => c.put(url.pathname, copy));
    }
    return page;
  }).catch(() => caches.match(url.pathname).then((hit) => hit || caches.match(BASE + '/offline'))));
});
"""


@routes.get("/sw.js")
def service_worker() -> Response:
    return Response(WORKER, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@routes.get("/offline")
def offline(ctx: C) -> HTMLResponse:
    return ctx.page("offline.html")
