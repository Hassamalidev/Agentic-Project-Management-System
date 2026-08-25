"""Unit tests for the permission matrix and scope resolution.

Pure logic, no database. These guard the *design* claims made in
docs/003-permission-matrix.md - the kind of thing that is easy to break with a
one-line edit to the registry and hard to notice in a manual click-through.
"""

from __future__ import annotations

import pytest

from app.core.errors import PermissionDenied
from app.permissions.checker import EffectivePermissions
from app.permissions.registry import (
    ADMIN,
    ALL_PERMISSIONS,
    CLIENT,
    DEVELOPER,
    HR,
    PERMISSIONS_BY_KEY,
    PROJECT_MANAGER,
    ROLE_DEFINITIONS,
    ROLE_DEFINITIONS_BY_SLUG,
    SCOPE_RANK,
    SUPER_ADMIN,
    Action,
    Resource,
    Scope,
    widest,
)


def grants_for(slug: str) -> dict[str, Scope]:
    return {p.key: s for p, s in ROLE_DEFINITIONS_BY_SLUG[slug].grants}


def principal(slug: str, **kw) -> EffectivePermissions:
    import uuid

    return EffectivePermissions(
        user_id=kw.get("user_id", uuid.uuid4()),
        organization_id=kw.get("organization_id", uuid.uuid4()),
        role_slugs=(slug,),
        grants=grants_for(slug),
    )


# ---------------------------------------------------------------------------
# Registry integrity
# ---------------------------------------------------------------------------
class TestRegistryIntegrity:
    def test_no_duplicate_permissions(self) -> None:
        keys = [p.key for p in ALL_PERMISSIONS]
        assert len(keys) == len(set(keys)), "the permission vocabulary contains duplicates"

    def test_every_granted_permission_is_registered(self) -> None:
        """A role cannot grant something the vocabulary does not define.

        Without this, a typo in a role definition would seed a grant that no
        route ever checks - i.e. a permission that silently does nothing.
        """
        for definition in ROLE_DEFINITIONS:
            for permission, _ in definition.grants:
                assert permission.key in PERMISSIONS_BY_KEY, (
                    f"{definition.slug} grants unregistered permission {permission.key}"
                )

    def test_role_slugs_unique(self) -> None:
        slugs = [r.slug for r in ROLE_DEFINITIONS]
        assert len(slugs) == len(set(slugs))

    def test_no_duplicate_grants_within_a_role(self) -> None:
        for definition in ROLE_DEFINITIONS:
            keys = [p.key for p, _ in definition.grants]
            assert len(keys) == len(set(keys)), f"{definition.slug} lists a permission twice"

    def test_scope_ranking_is_total_and_ordered(self) -> None:
        assert set(SCOPE_RANK) == set(Scope)
        ordered = [
            Scope.NONE,
            Scope.OWN,
            Scope.ASSIGNED,
            Scope.PROJECT,
            Scope.ORGANIZATION,
            Scope.ALL,
        ]
        ranks = [SCOPE_RANK[s] for s in ordered]
        assert ranks == sorted(ranks) and len(set(ranks)) == len(ranks)


# ---------------------------------------------------------------------------
# The isolation guarantees the roles are supposed to provide
# ---------------------------------------------------------------------------
class TestRoleBoundaries:
    def test_only_super_admin_holds_all_scope(self) -> None:
        """ALL scope crosses tenant boundaries; nobody else may have it."""
        for definition in ROLE_DEFINITIONS:
            if definition.slug == SUPER_ADMIN:
                continue
            offenders = [p.key for p, s in definition.grants if s == Scope.ALL]
            assert not offenders, f"{definition.slug} holds ALL scope on {offenders}"

    def test_super_admin_holds_everything(self) -> None:
        assert len(grants_for(SUPER_ADMIN)) == len(ALL_PERMISSIONS)
        assert all(s == Scope.ALL for s in grants_for(SUPER_ADMIN).values())

    def test_only_super_admin_is_a_platform_role(self) -> None:
        platform = [r.slug for r in ROLE_DEFINITIONS if r.is_platform_role]
        assert platform == [SUPER_ADMIN]

    @pytest.mark.parametrize(
        "resource",
        [
            Resource.EMPLOYEE,
            Resource.LEAVE_REQUEST,
            Resource.ATTENDANCE,
            Resource.PERFORMANCE_REVIEW,
        ],
    )
    def test_hr_data_is_isolated_from_delivery_roles(self, resource: Resource) -> None:
        """The Phase 3 requirement, asserted in Phase 1 so it cannot regress.

        Developers keep OWN-scope access to their own leave and attendance -
        that is self-service, not HR visibility - so only wider scopes count as
        a violation.
        """
        for slug in (ADMIN, PROJECT_MANAGER, CLIENT, DEVELOPER):
            for key, scope in grants_for(slug).items():
                if key.startswith(f"{resource}:"):
                    assert SCOPE_RANK[scope] <= SCOPE_RANK[Scope.OWN], (
                        f"{slug} reaches {key} at {scope}, which exposes other people's HR records"
                    )

    @pytest.mark.parametrize(
        "resource",
        [Resource.PROJECT, Resource.EPIC, Resource.SPRINT, Resource.TASK, Resource.COMMENT],
    )
    def test_hr_cannot_see_delivery_data(self, resource: Resource) -> None:
        """The stated requirement: HR gets no project or task visibility."""
        leaked = [k for k in grants_for(HR) if k.startswith(f"{resource}:")]
        assert not leaked, f"HR holds {leaked}"

    def test_client_is_read_only_apart_from_commenting(self) -> None:
        write_actions = {Action.CREATE, Action.UPDATE, Action.DELETE, Action.MANAGE, Action.ASSIGN}
        for key in grants_for(CLIENT):
            resource, action = key.split(":", 1)
            if Action(action) in write_actions:
                assert key == "comment:create", f"client can perform {key}"

    def test_client_cannot_see_cost_or_internal_data(self) -> None:
        forbidden = (Resource.TIME_ENTRY, Resource.AUDIT_LOG, Resource.USER, Resource.EMPLOYEE)
        for resource in forbidden:
            leaked = [k for k in grants_for(CLIENT) if k.startswith(f"{resource}:")]
            assert not leaked, f"client holds {leaked}"

    def test_client_never_exceeds_project_scope(self) -> None:
        for key, scope in grants_for(CLIENT).items():
            assert SCOPE_RANK[scope] <= SCOPE_RANK[Scope.PROJECT], f"{key} at {scope}"

    def test_admin_cannot_create_or_delete_organizations(self) -> None:
        assert "organization:create" not in grants_for(ADMIN)
        assert "organization:delete" not in grants_for(ADMIN)

    def test_developer_updates_only_assigned_tasks(self) -> None:
        g = grants_for(DEVELOPER)
        assert g["task:update"] == Scope.ASSIGNED
        assert g["task:read"] == Scope.PROJECT  # can see the board, edit only their own

    def test_project_manager_is_wider_than_developer_on_delivery(self) -> None:
        pm, dev = grants_for(PROJECT_MANAGER), grants_for(DEVELOPER)
        for key in ("task:update", "sprint:create", "task:assign"):
            pm_scope = pm.get(key, Scope.NONE)
            dev_scope = dev.get(key, Scope.NONE)
            assert SCOPE_RANK[pm_scope] >= SCOPE_RANK[dev_scope], key

    def test_nobody_but_admin_and_super_admin_can_assign_roles(self) -> None:
        for slug in (HR, PROJECT_MANAGER, DEVELOPER, CLIENT):
            assert "role:assign" not in grants_for(slug), f"{slug} can assign roles"


# ---------------------------------------------------------------------------
# Scope resolution
# ---------------------------------------------------------------------------
class TestScopeResolution:
    def test_widest_wins_across_roles(self) -> None:
        """Holding two roles grants the wider scope, not the narrower one."""
        assert widest(Scope.ASSIGNED, Scope.PROJECT) == Scope.PROJECT
        assert widest(Scope.ORGANIZATION, Scope.OWN) == Scope.ORGANIZATION
        assert widest(Scope.NONE, Scope.NONE) == Scope.NONE

    def test_missing_permission_resolves_to_none(self) -> None:
        p = principal(DEVELOPER)
        assert p.scope_for(Resource.AUDIT_LOG, Action.LIST) == Scope.NONE

    def test_has_respects_minimum_scope(self) -> None:
        p = principal(DEVELOPER)
        assert p.has(Resource.TASK, Action.UPDATE, min_scope=Scope.ASSIGNED)
        assert not p.has(Resource.TASK, Action.UPDATE, min_scope=Scope.PROJECT)
        assert not p.has(Resource.TASK, Action.UPDATE, min_scope=Scope.ORGANIZATION)

    def test_require_returns_the_granted_scope(self) -> None:
        p = principal(PROJECT_MANAGER)
        assert p.require(Resource.TASK, Action.UPDATE) == Scope.PROJECT

    def test_require_raises_with_diagnostic_detail(self) -> None:
        p = principal(DEVELOPER)
        with pytest.raises(PermissionDenied) as exc:
            p.require(Resource.USER, Action.CREATE, min_scope=Scope.ORGANIZATION)
        details = exc.value.details
        assert details["required_permission"] == "user:create"
        assert details["required_scope"] == "organization"
        assert details["granted_scope"] == "none"

    def test_platform_admin_detected_by_scope_not_by_role_name(self) -> None:
        """A custom platform role must behave exactly like the built-in one."""
        assert principal(SUPER_ADMIN).is_platform_admin
        assert not principal(ADMIN).is_platform_admin

        import uuid

        custom = EffectivePermissions(
            user_id=uuid.uuid4(),
            organization_id=None,
            role_slugs=("some_custom_operator_role",),
            grants={"user:read": Scope.ALL},
        )
        assert custom.is_platform_admin

    def test_combined_roles_take_the_wider_scope(self) -> None:
        import uuid

        merged: dict[str, Scope] = {}
        for slug in (DEVELOPER, PROJECT_MANAGER):
            for key, scope in grants_for(slug).items():
                merged[key] = widest(merged.get(key, Scope.NONE), scope)

        combined = EffectivePermissions(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role_slugs=(DEVELOPER, PROJECT_MANAGER),
            grants=merged,
        )
        # Developer alone would cap this at ASSIGNED.
        assert combined.scope_for(Resource.TASK, Action.UPDATE) == Scope.PROJECT
        assert combined.has(Resource.SPRINT, Action.CREATE, min_scope=Scope.PROJECT)
        # Neither role grants HR access, so the union must not invent it.
        assert combined.scope_for(Resource.EMPLOYEE, Action.READ) == Scope.NONE
