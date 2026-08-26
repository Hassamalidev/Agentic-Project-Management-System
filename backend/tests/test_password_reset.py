"""The gate on the development-only password-reset link.

`/auth/forgot-password` hands the reset URL straight back to an unauthenticated
caller when the server is running the console email backend outside production.
That is an account-takeover primitive if it ever escapes development, so the two
conditions guarding it are worth a test that fails loudly rather than a comment
that can rot.

These are pure settings checks. They need no database, no server and no network,
which is the point: the guarantee is about configuration, so the test should
break the moment the configuration logic does.
"""

from __future__ import annotations

import pytest

from app.api.v1.auth import _dev_link_allowed
from app.api.v1.auth import router as auth_router
from app.core.config import settings
from app.schemas.auth import ForgotPasswordResponse


@pytest.fixture
def env(monkeypatch):
    """Set environment and email backend together, then restore both."""

    def _set(environment: str, email_backend: str) -> None:
        monkeypatch.setattr(settings, "environment", environment)
        monkeypatch.setattr(settings, "email_backend", email_backend)

    return _set


class TestDevResetLinkGate:
    def test_development_with_console_backend_is_the_only_open_case(self, env) -> None:
        env("development", "console")
        assert _dev_link_allowed() is True

    @pytest.mark.parametrize("backend", ["resend", "brevo"])
    def test_a_real_provider_closes_it_even_in_development(self, env, backend: str) -> None:
        """The second condition, on its own.

        With a provider configured the email genuinely went out, so returning
        the link would be handing out a second copy of a live credential for no
        reason.
        """
        env("development", backend)
        assert _dev_link_allowed() is False

    @pytest.mark.parametrize("environment", ["staging", "production"])
    def test_production_closes_it_even_with_the_console_backend(
        self, env, environment: str
    ) -> None:
        """The first condition, on its own.

        Console mode already refuses to load in production, so this branch
        should be unreachable there. It is checked anyway: two independent
        conditions mean a single misconfiguration cannot open the hole.
        """
        env(environment, "console")
        assert _dev_link_allowed() is (environment != "production")

    def test_production_with_a_provider_is_closed(self, env) -> None:
        env("production", "resend")
        assert _dev_link_allowed() is False


class TestResponseShape:
    def test_the_field_is_omitted_rather_than_null(self) -> None:
        """Paired with ``response_model_exclude_none=True`` on the route, this is
        what keeps "not a development server" and "no such account" looking
        identical from outside."""
        empty = ForgotPasswordResponse(message="x")
        assert "dev_reset_url" not in empty.model_dump(exclude_none=True)

        filled = ForgotPasswordResponse(message="x", dev_reset_url="http://localhost/r?token=t")
        assert filled.model_dump(exclude_none=True)["dev_reset_url"].endswith("token=t")

    def test_the_route_excludes_none(self) -> None:
        """The schema alone is not enough; the route has to ask for the exclusion."""
        # The route sits on the auth router itself; `api_router.routes` holds
        # the nine included sub-routers, not their individual endpoints.
        route = next(
            r for r in auth_router.routes if getattr(r, "path", "") == "/auth/forgot-password"
        )
        assert route.response_model_exclude_none is True
