"""Application factory."""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import RedirectResponse

from . import __version__, errors, hubevents, jobs, portal, web
from .accounts import LoginThrottle
from .api import (
    accounts,
    auth,
    backups,
    billing,
    content,
    courses,
    dashboard,
    deliveries,
    files,
    importer,
    keys,
    members,
    products,
    sessions,
    settings,
    system,
    users,
    webhooks,
)
from .config import Settings
from .db import migrate

log = logging.getLogger("members")

# Routers for features, in the order they appear in the API docs.
FEATURES = [
    system,
    auth,
    accounts,
    users,
    keys,
    settings,
    backups,
    products,
    content,
    files,
    courses,
    sessions,
    dashboard,
    billing,
    deliveries,
    webhooks,
    importer,
    members,
]


def create_app(config: Settings | None = None) -> FastAPI:
    config = config or Settings.from_env()
    hubevents.enabled = config.hub

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        applied = migrate(config)
        if applied:
            log.info("Applied migrations: %s", ", ".join(applied))
        stop = threading.Event()
        thread = None
        if config.hub:
            from .hub import keep_settings_current, report_started

            threading.Thread(target=report_started, args=(config,), name="hub-started", daemon=True).start()
            threading.Thread(
                target=keep_settings_current, args=(config, stop), name="hub-settings", daemon=True
            ).start()
        if config.hub and config.run_worker:
            threading.Thread(target=hubevents.keep_sending, args=(config, stop), name="hub-events", daemon=True).start()
        if config.run_worker:
            from .worker import Worker

            thread = threading.Thread(target=Worker(config).run, args=(stop,), name="mb-worker", daemon=True)
            thread.start()
        yield
        stop.set()
        if thread is not None:
            thread.join(timeout=30)

    prefix = config.prefix
    app = FastAPI(
        title="Members API",
        version=__version__,
        summary="Memberships, courses and downloads, self-hosted. Part of Studio Apps.",
        lifespan=lifespan,
        openapi_url=f"{prefix}/api/v1/openapi.json",
        docs_url=f"{prefix}/api/docs",
        redoc_url=None,
    )
    app.state.settings = config
    app.state.jobs = [job.name for job in jobs.JOBS]
    app.state.login_throttle = LoginThrottle()
    errors.install(app)

    frame_policy = f"frame-ancestors {config.frame_ancestors}"
    frame_option = "SAMEORIGIN" if config.frame_ancestors == "'self'" else None

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        # Only StudioHub on the same host may show Members in a tab (no clickjacking).
        response.headers.setdefault("Content-Security-Policy", frame_policy)
        if frame_option:
            response.headers.setdefault("X-Frame-Options", frame_option)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    v1 = APIRouter(prefix=f"{prefix}/api/v1")
    for module in FEATURES:
        v1.include_router(module.router)
    app.include_router(v1)
    portal.install(app, prefix)  # what members see, at /my/
    if prefix:

        @app.get(prefix, include_in_schema=False)
        def to_base() -> RedirectResponse:
            return RedirectResponse(config.base_path)

    if config.hub:
        from studioapps.hub import GatewayOnly

        from .errors import problems
        from .hub import HubScope, hub_keys, studio_router

        # The hub's own calls, on the internal network, at /_studio/ (not under the base path).
        app.include_router(studio_router(config, hub_keys(config)))

    app.include_router(web.router, prefix=prefix)  # last: it answers every other GET with the web app
    if config.hub:
        # Outermost first: only the gateway may say who someone is, then each request is for
        # the account and person it names.
        app.add_middleware(HubScope, settings=config)
        health = f"{prefix}/api/v1/health"  # Docker's check, from inside
        app.add_middleware(
            GatewayOnly, name="Members", gateway_ips=config.gateway_ips, problems=problems, open_paths=[health]
        )
    return app
