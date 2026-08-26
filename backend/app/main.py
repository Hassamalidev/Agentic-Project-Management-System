"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import sys
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1 import api_router, health_router
from app.core.config import settings
from app.core.db import engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware, SecurityHeadersMiddleware
from app.core.rls_check import verify_rls_or_fail
from app.services import email as email_service

configure_logging()
log = get_logger(__name__)

DESCRIPTION = """
Multi-tenant project management API for software houses.

**Authentication.** `POST /api/v1/auth/login` returns a short-lived access token
in the response body and sets an httpOnly refresh cookie. Send the access token
as `Authorization: Bearer <token>`; call `POST /api/v1/auth/refresh` when it
expires.

**Authorization.** Every route enforces a `resource:action` permission at the
route level, resolved from the database on each request. `GET /api/v1/auth/me`
returns the caller's effective permission map so a client can hide controls it
knows will be refused - the server still checks.
"""


async def _wait_for_database(attempts: int = 5) -> None:
    """Hold startup until the database answers, rather than failing on attempt one.

    Neon's compute auto-suspends when idle, and the pooled endpoint the
    application connects through is not necessarily warm just because Alembic
    has finished: migrations run against the direct endpoint. A ten second
    connect timeout is right for a request, where a caller is waiting, and wrong
    for boot, where nobody is.

    Roughly thirty seconds of backoff in total. If it still cannot connect, the
    reason is raised as-is: an unreachable database and a wrong password should
    not be made to look the same.
    """
    delay = 2.0
    for attempt in range(1, attempts + 1):
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            if attempt > 1:
                log.info("database_ready", attempt=attempt)
            return
        except Exception as exc:
            if attempt == attempts:
                log.error(
                    "database_unreachable",
                    attempts=attempts,
                    error=f"{type(exc).__name__}: {exc}"[:400],
                )
                raise
            log.warning(
                "database_not_ready",
                attempt=attempt,
                of=attempts,
                retrying_in_seconds=delay,
                error=f"{type(exc).__name__}: {exc}"[:200],
            )
            await asyncio.sleep(delay)
            delay *= 2


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info(
        "application_starting",
        environment=settings.environment,
        rls_enabled=settings.enable_rls,
        email_backend=settings.email_backend,
    )
    # Build the email sender now rather than on the first password reset.
    #
    # `get_email_sender` raises when a provider is named but its API key is
    # missing. Until this line it was only called from inside a BackgroundTask,
    # so that mistake produced the worst possible failure: the app booted, health
    # went green, `/auth/forgot-password` answered 202 "check your inbox", and
    # the error landed in the logs after the response had already gone.
    #
    # It is pure configuration, so it is checked before the database: a typo in
    # an environment variable should fail in milliseconds, not after a cold Neon
    # compute has finished waking up.
    email_service.get_email_sender()

    if settings.is_production and settings.allow_demo_accounts:
        # Deliberate, but it should never be a surprise to whoever reads these
        # logs six months from now.
        log.warning(
            "demo_accounts_published",
            detail=(
                "ALLOW_DEMO_ACCOUNTS is on, so GET /auth/demo-accounts publishes "
                "the seeded demo logins and their shared password to anyone. "
                "Correct for a public showcase; wrong for real data."
            ),
        )

    if not settings.email_configured:
        # Not fatal. Deploying with a database URL and nothing else is a
        # supported way to run this, and refusing to boot would turn "no mail
        # provider yet" into "the site is down". It is worth being loud about,
        # because the flows that need delivery will now decline rather than work.
        log.warning(
            "email_delivery_disabled",
            backend=settings.email_backend,
            consequence=(
                "Password reset, email verification and invitation messages "
                "cannot be delivered. The endpoints will say so. Set "
                "EMAIL_BACKEND with a matching API key to enable them."
            ),
        )

    # Confirms the database half of tenant isolation is actually in force.
    # Aborts startup in production if it is not - see app.core.rls_check.
    #
    # Anything that raises inside this block aborts startup, and uvicorn exits
    # with status 3. That code on its own says only "startup failed", and a
    # deploy log that ends on it is unactionable: the reason is what matters and
    # it can be lost, because uvicorn reports it through the logging stack that
    # this application has just reconfigured. So the reason is also written
    # straight to stderr, unformatted, where no logging configuration can
    # swallow it.
    try:
        await _wait_for_database()
        await verify_rls_or_fail(engine)
    except Exception as exc:
        print(
            f"{chr(10)}Startup failed: {type(exc).__name__}: {exc}{chr(10)}",
            file=sys.stderr,
            flush=True,
        )
        traceback.print_exc(file=sys.stderr)
        sys.stderr.flush()
        raise

    yield
    # Render sends SIGTERM on both deploy and idle spin-down, so this runs often.
    await engine.dispose()
    log.info("application_stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Project Management API",
        description=DESCRIPTION,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        openapi_url="/openapi.json",
    )

    # Middleware runs bottom-up on the request path, so RequestContext is added
    # last in order to run first and have a request_id bound before anything else
    # logs or fails.
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # For origins that cannot be listed, chiefly per-branch preview
        # deployments. Starlette treats the list and the pattern as alternatives,
        # so an origin matching either is allowed.
        allow_origin_regex=settings.cors_regex,
        allow_credentials=True,  # required for the refresh cookie
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "name": "Project Management API",
            "version": "0.1.0",
            "docs": "/docs" if not settings.is_production else "disabled in production",
            "health": "/health/live",
        }

    return app


app = create_app()
