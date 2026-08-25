"""Request-scoped context: request id, access logging, security headers."""

from __future__ import annotations

import ipaddress
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings

log = structlog.get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assign a request id, bind it to the logger, and emit one access line.

    The id is echoed back in the response header and included in every error
    body, so a user reporting "it failed" can hand over one string that finds
    the exact request in Render's logs.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        request.state.request_id = request_id

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id, method=request.method, path=request.url.path
        )

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # The exception handlers build the response; this only records timing
            # for the failed request before re-raising.
            log.error(
                "request_failed", duration_ms=round((time.perf_counter() - started) * 1000, 2)
            )
            raise

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        response.headers["Server-Timing"] = f"app;dur={duration_ms}"

        # Health checks fire constantly (Render pings, uptime pollers) and would
        # otherwise drown out real traffic in the logs.
        if request.url.path not in {"/health", "/health/live"}:
            log.info("request", status_code=response.status_code, duration_ms=duration_ms)
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Baseline hardening headers.

    The API serves JSON only, so a restrictive CSP costs nothing here; the
    frontend sets its own on Vercel.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
        )
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


def client_ip(request: Request) -> str | None:
    """Best-effort client IP, validated.

    Both Render and Vercel terminate TLS and proxy, so ``request.client.host`` is
    the proxy. X-Forwarded-For's leftmost entry is the original client - it is
    spoofable in general, but here the platform rewrites the header, so the
    leftmost value is what the edge saw.

    The value is parsed before being returned: it lands in a Postgres INET
    column, and a caller sending "X-Forwarded-For: nonsense" would otherwise
    turn every audited request into a 500.
    """
    forwarded = request.headers.get("x-forwarded-for")
    candidate = (
        forwarded.split(",")[0].strip()
        if forwarded
        else (request.client.host if request.client else None)
    )
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        log.debug("discarded_unparseable_client_ip", value=candidate[:64])
        return None
