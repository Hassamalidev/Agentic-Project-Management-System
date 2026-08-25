"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router, health_router
from app.core.config import settings
from app.core.db import engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware, SecurityHeadersMiddleware
from app.core.rls_check import verify_rls_or_fail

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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info(
        "application_starting",
        environment=settings.environment,
        rls_enabled=settings.enable_rls,
        email_backend=settings.email_backend,
    )
    # Confirms the database half of tenant isolation is actually in force.
    # Aborts startup in production if it is not - see app.core.rls_check.
    await verify_rls_or_fail(engine)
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
