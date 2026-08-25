"""The demo-accounts endpoint must be inert in production.

This endpoint is unauthenticated and returns working credentials, so the guard
around it is the whole feature. A regression here would publish six known
logins on a live sign-in page, which is exactly the kind of thing that survives
code review because the happy path still looks correct.

The tests use a session that raises on any query: in production the endpoint has
to refuse *before* reaching the database, so touching it at all is a failure.
"""

from __future__ import annotations

import pytest

from app.api.v1 import auth as auth_routes
from app.core.config import settings
from app.demo import DEMO_PASSWORD, DEMO_PEOPLE


class ExplodingSession:
    """Any query is a test failure."""

    async def scalar(self, *args, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("production must not query for demo accounts")

    async def scalars(self, *args, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("production must not query for demo accounts")


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))


class TestProductionGuard:
    async def test_disabled_in_production(self, production) -> None:
        result = await auth_routes.demo_accounts(ExplodingSession())
        assert result.enabled is False

    async def test_no_credentials_leak_in_production(self, production) -> None:
        result = await auth_routes.demo_accounts(ExplodingSession())
        assert result.password is None
        assert result.accounts == []
        assert result.organization is None

    async def test_guard_runs_before_any_database_access(self, production) -> None:
        """The ExplodingSession is the assertion.

        Checking the environment first matters beyond tidiness: a production
        deployment that happened to contain seeded demo rows must still refuse,
        so the answer cannot depend on what is in the database.
        """
        await auth_routes.demo_accounts(ExplodingSession())


class TestDemoDefinition:
    def test_every_person_has_a_distinct_email(self) -> None:
        emails = [p.email for p in DEMO_PEOPLE]
        assert len(emails) == len(set(emails))

    def test_password_meets_the_policy_it_will_be_checked_against(self) -> None:
        """The seeder hashes this password and the login form validates it.

        If it ever stopped satisfying the policy, seeding would still succeed and
        every demo login would fail with a message about password strength.
        """
        from app.schemas.common import MIN_PASSWORD_LENGTH, validate_password_strength

        assert len(DEMO_PASSWORD) >= MIN_PASSWORD_LENGTH
        assert validate_password_strength(DEMO_PASSWORD) == DEMO_PASSWORD

    def test_roles_referenced_are_real_built_in_roles(self) -> None:
        from app.permissions.registry import ROLE_DEFINITIONS_BY_SLUG

        for person in DEMO_PEOPLE:
            assert person.role_slug in ROLE_DEFINITIONS_BY_SLUG, person.email

    def test_every_person_explains_what_they_demonstrate(self) -> None:
        """The point of the demo is the differences between roles."""
        for person in DEMO_PEOPLE:
            assert person.summary.strip(), person.email
            assert len(person.summary) > 20, person.email

    def test_the_seeder_and_the_endpoint_share_one_definition(self) -> None:
        """Guards against the two drifting apart and advertising missing logins."""
        from app.cli.demo import PEOPLE

        assert [p[0] for p in PEOPLE] == [p.email for p in DEMO_PEOPLE]
        assert [p[3] for p in PEOPLE] == [p.role_slug for p in DEMO_PEOPLE]
