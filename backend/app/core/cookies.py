"""Refresh-cookie handling.

The refresh token is an httpOnly cookie and never reaches JavaScript. The access
token is returned in the response body and held in memory by the SPA, so a page
reload silently re-authenticates via ``/auth/refresh`` rather than reading a
token out of localStorage.

Deployment note: the frontend is served from Vercel and rewrites ``/api/*`` to
the Render backend, so the browser sees a single origin and this cookie is
first-party with ``SameSite=Lax``. If you ever point the SPA directly at the
Render URL, ``COOKIE_SAMESITE`` must become ``none`` (and ``COOKIE_SECURE`` true)
- at which point Safari's ITP and Brave will drop it, and CSRF protection stops
being free. Keeping the proxy is the cheaper path.
"""

from __future__ import annotations

from fastapi import Response

from app.core.config import settings


def set_refresh_cookie(
    response: Response, token: str, *, max_age_seconds: int | None = None
) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=token,
        max_age=max_age_seconds or settings.refresh_token_ttl_days * 24 * 3600,
        # Scoped to the auth routes so it is not attached to every API call -
        # a refresh token has no business travelling with ordinary requests.
        path=settings.refresh_cookie_path,
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )


def clear_refresh_cookie(response: Response) -> None:
    # Attributes must match the ones used when setting, or the browser keeps
    # the original cookie and "logout" silently does nothing.
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=settings.refresh_cookie_path,
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )
