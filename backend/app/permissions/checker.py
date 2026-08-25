"""Resolving a user's effective permissions and enforcing them.

Effective permissions are recomputed from the database on every request. That is
one indexed three-table join, and it buys immediate revocation: removing a role
takes effect on the user's very next call rather than whenever their access
token happens to expire. If this ever shows up in profiling, the fix is a short
TTL cache keyed on ``(user_id, roles_updated_at)`` - not moving grants into the
JWT, which would reintroduce the staleness.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermissionDenied
from app.models.rbac import Permission as PermissionModel
from app.models.rbac import Role, RolePermission, UserRole
from app.permissions.registry import SCOPE_RANK, Action, Resource, Scope, widest


@dataclass(frozen=True, slots=True)
class EffectivePermissions:
    """A resolved, immutable snapshot of what one user may do right now."""

    user_id: UUID
    organization_id: UUID | None
    role_slugs: tuple[str, ...] = ()
    grants: dict[str, Scope] = field(default_factory=dict)

    def scope_for(self, resource: Resource, action: Action) -> Scope:
        return self.grants.get(f"{resource}:{action}", Scope.NONE)

    def has(self, resource: Resource, action: Action, *, min_scope: Scope = Scope.OWN) -> bool:
        return SCOPE_RANK[self.scope_for(resource, action)] >= SCOPE_RANK[min_scope]

    @property
    def is_platform_admin(self) -> bool:
        """True when this principal operates above any single tenant.

        Derived from holding an ALL-scoped grant, not from a role name, so a
        custom platform role behaves identically to the built-in Super Admin.
        """
        return any(s == Scope.ALL for s in self.grants.values())

    def require(self, resource: Resource, action: Action, *, min_scope: Scope = Scope.OWN) -> Scope:
        scope = self.scope_for(resource, action)
        if SCOPE_RANK[scope] < SCOPE_RANK[min_scope]:
            raise PermissionDenied(
                f"Requires '{resource}:{action}'.",
                details={
                    "required_permission": f"{resource}:{action}",
                    "required_scope": str(min_scope),
                    "granted_scope": str(scope),
                },
            )
        return scope


async def load_effective_permissions(
    session: AsyncSession, *, user_id: UUID, organization_id: UUID | None
) -> EffectivePermissions:
    """Collapse every role the user holds into one permission -> widest-scope map."""
    stmt = (
        select(
            PermissionModel.resource,
            PermissionModel.action,
            RolePermission.scope,
            Role.slug,
        )
        .join(RolePermission, RolePermission.permission_id == PermissionModel.id)
        .join(Role, Role.id == RolePermission.role_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    )
    rows = (await session.execute(stmt)).all()

    grants: dict[str, Scope] = {}
    slugs: set[str] = set()
    for resource, action, scope, slug in rows:
        slugs.add(slug)
        key = f"{resource}:{action}"
        # Two roles may grant the same permission at different scopes; the user
        # gets the wider of the two.
        grants[key] = widest(grants.get(key, Scope.NONE), Scope(scope))

    return EffectivePermissions(
        user_id=user_id,
        organization_id=organization_id,
        role_slugs=tuple(sorted(slugs)),
        grants=grants,
    )
