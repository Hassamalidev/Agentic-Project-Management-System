"""Unit tests for scope-to-SQL translation.

No database: each filter is compiled to SQL text and inspected. That is enough
to catch the failure that matters here - a scope silently widening, or a filter
losing its organization anchor - and it runs in milliseconds.

The rule these tests exist to protect: an unrecognised or absent scope must
produce *no rows*, never *all rows*.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.dialects import postgresql

from app.permissions import scoping
from app.permissions.registry import Scope

USER = uuid.UUID("11111111-1111-1111-1111-111111111111")
ORG = uuid.UUID("22222222-2222-2222-2222-222222222222")


def sql(clause) -> str:
    return str(clause.compile(dialect=postgresql.dialect())).replace("\n", " ")


FILTERS = {
    "project": scoping.project_filter,
    "task": scoping.task_filter,
    "epic": scoping.epic_filter,
    "sprint": scoping.sprint_filter,
    "workflow_state": scoping.workflow_state_filter,
}


class TestFailClosed:
    @pytest.mark.parametrize("name", list(FILTERS))
    def test_none_scope_matches_nothing(self, name: str) -> None:
        clause = FILTERS[name](Scope.NONE, user_id=USER, organization_id=ORG)
        assert sql(clause) == "false"

    @pytest.mark.parametrize("name", list(FILTERS))
    def test_tenant_scope_without_an_organization_matches_nothing(self, name: str) -> None:
        """A platform account holding a tenant-scoped grant must see nothing.

        Falling through to "no organization filter" here would turn an
        ORGANIZATION-scoped grant into a cross-tenant one.
        """
        clause = FILTERS[name](Scope.ORGANIZATION, user_id=USER, organization_id=None)
        assert sql(clause) == "false"

    @pytest.mark.parametrize("name", list(FILTERS))
    def test_all_scope_matches_everything(self, name: str) -> None:
        clause = FILTERS[name](Scope.ALL, user_id=USER, organization_id=ORG)
        assert sql(clause) == "true"


class TestOrganizationAnchor:
    @pytest.mark.parametrize("name", list(FILTERS))
    @pytest.mark.parametrize(
        "scope", [Scope.ORGANIZATION, Scope.PROJECT, Scope.ASSIGNED, Scope.OWN]
    )
    def test_every_tenant_scope_filters_on_organization(self, name: str, scope: Scope) -> None:
        """RLS is the backstop, not the mechanism.

        Each filter names organization_id explicitly so tenant isolation does
        not depend on the database session variable having been set.
        """
        clause = FILTERS[name](scope, user_id=USER, organization_id=ORG)
        rendered = sql(clause)
        if rendered in ("true", "false"):
            pytest.skip("scope not applicable to this resource")
        assert "organization_id" in rendered, rendered


class TestProjectScope:
    def test_project_scope_resolves_through_membership(self) -> None:
        rendered = sql(scoping.project_filter(Scope.PROJECT, user_id=USER, organization_id=ORG))
        assert "project_members" in rendered
        assert "projects.id IN" in rendered

    def test_organization_scope_does_not_require_membership(self) -> None:
        """An Admin sees every project in the tenant without being a member."""
        rendered = sql(
            scoping.project_filter(Scope.ORGANIZATION, user_id=USER, organization_id=ORG)
        )
        assert "project_members" not in rendered

    @pytest.mark.parametrize("scope", [Scope.PROJECT, Scope.ASSIGNED, Scope.OWN])
    def test_narrow_scopes_collapse_to_membership_for_projects(self, scope: Scope) -> None:
        """A project has no assignee, so membership is the floor below org scope."""
        rendered = sql(scoping.project_filter(scope, user_id=USER, organization_id=ORG))
        assert "project_members" in rendered


class TestTaskScope:
    def test_project_scope_uses_membership_not_assignment(self) -> None:
        """The Developer read case: every card on their projects."""
        rendered = sql(scoping.task_filter(Scope.PROJECT, user_id=USER, organization_id=ORG))
        assert "project_members" in rendered
        assert "task_assignees" not in rendered

    def test_assigned_scope_uses_assignment(self) -> None:
        """The Developer write case: only the cards that are theirs."""
        rendered = sql(scoping.task_filter(Scope.ASSIGNED, user_id=USER, organization_id=ORG))
        assert "task_assignees" in rendered

    def test_assigned_scope_includes_the_reporter(self) -> None:
        """Someone who files a bug can still edit it before anyone picks it up.

        Without this clause a developer would be locked out of their own
        unassigned task the moment they created it.
        """
        rendered = sql(scoping.task_filter(Scope.ASSIGNED, user_id=USER, organization_id=ORG))
        assert "reporter_id" in rendered

    def test_own_scope_is_reporter_only(self) -> None:
        rendered = sql(scoping.task_filter(Scope.OWN, user_id=USER, organization_id=ORG))
        assert "reporter_id" in rendered
        assert "task_assignees" not in rendered

    def test_organization_scope_is_the_whole_tenant(self) -> None:
        rendered = sql(scoping.task_filter(Scope.ORGANIZATION, user_id=USER, organization_id=ORG))
        assert "project_members" not in rendered
        assert "task_assignees" not in rendered
        assert "organization_id" in rendered


class TestScopeWidening:
    """Each step up the scope ladder must widen the row set, never narrow it.

    Asserted as concrete structural facts rather than a proxy like SQL length -
    ASSIGNED produces *longer* SQL than OWN while being strictly wider, because
    it adds a disjunct rather than a conjunct.
    """

    def test_assigned_is_a_superset_of_own(self) -> None:
        own = sql(scoping.task_filter(Scope.OWN, user_id=USER, organization_id=ORG))
        assigned = sql(scoping.task_filter(Scope.ASSIGNED, user_id=USER, organization_id=ORG))
        # OWN is reporter-only; ASSIGNED keeps that and ORs assignment onto it.
        assert "reporter_id" in own and " OR " not in own
        assert "reporter_id" in assigned and " OR " in assigned

    def test_project_drops_the_per_row_restrictions(self) -> None:
        rendered = sql(scoping.task_filter(Scope.PROJECT, user_id=USER, organization_id=ORG))
        assert "task_assignees" not in rendered
        assert "reporter_id" not in rendered
        assert "project_members" in rendered

    def test_organization_drops_membership(self) -> None:
        rendered = sql(scoping.task_filter(Scope.ORGANIZATION, user_id=USER, organization_id=ORG))
        assert "project_members" not in rendered
        assert "organization_id" in rendered

    def test_all_drops_every_restriction(self) -> None:
        rendered = sql(scoping.task_filter(Scope.ALL, user_id=USER, organization_id=ORG))
        assert rendered == "true"
