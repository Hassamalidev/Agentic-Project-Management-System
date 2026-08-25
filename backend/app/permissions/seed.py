"""Idempotent seeding of the permission vocabulary and the built-in roles.

Run on every deploy (``python -m app.cli.manage seed``). It reconciles the
database with :mod:`app.permissions.registry`:

* permissions missing from the database are inserted;
* built-in role grants are replaced wholesale, so editing the matrix in code and
  re-running is enough to roll the change out;
* custom, organization-owned roles are never touched.
"""

from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rbac import Permission as PermissionModel
from app.models.rbac import Role, RolePermission
from app.permissions.registry import ALL_PERMISSIONS, ROLE_DEFINITIONS

log = structlog.get_logger(__name__)


async def seed_permissions(session: AsyncSession) -> dict[str, PermissionModel]:
    existing = {p.key: p for p in (await session.scalars(select(PermissionModel))).all()}

    created = 0
    for perm in ALL_PERMISSIONS:
        if perm.key in existing:
            continue
        row = PermissionModel(resource=perm.resource, action=perm.action)
        session.add(row)
        existing[perm.key] = row
        created += 1

    if created:
        await session.flush()
    log.info("permissions_seeded", created=created, total=len(existing))
    return existing


async def seed_system_roles(session: AsyncSession) -> dict[str, Role]:
    """Create or refresh the six built-in global roles (organization_id IS NULL)."""
    permissions = await seed_permissions(session)

    existing_roles = {
        r.slug: r
        for r in (await session.scalars(select(Role).where(Role.organization_id.is_(None)))).all()
    }

    result: dict[str, Role] = {}
    for definition in ROLE_DEFINITIONS:
        role = existing_roles.get(definition.slug)
        if role is None:
            role = Role(
                organization_id=None,
                slug=definition.slug,
                name=definition.name,
                description=definition.description,
                is_system=True,
                is_platform_role=definition.is_platform_role,
            )
            session.add(role)
            await session.flush()
        else:
            role.name = definition.name
            role.description = definition.description
            role.is_system = True
            role.is_platform_role = definition.is_platform_role

        desired = {perm.key: scope for perm, scope in definition.grants}
        current = {
            rp.permission.key: rp
            for rp in (
                await session.scalars(
                    select(RolePermission).where(RolePermission.role_id == role.id)
                )
            ).all()
        }

        for key, scope in desired.items():
            perm_row = permissions.get(key)
            if perm_row is None:  # pragma: no cover - registry drift guard
                raise RuntimeError(f"Permission {key} is granted but not registered.")
            if key in current:
                current[key].scope = scope
            else:
                session.add(RolePermission(role_id=role.id, permission_id=perm_row.id, scope=scope))

        # Grants removed from the matrix in code must disappear from the database,
        # otherwise revoking a permission would silently be a no-op.
        for key, rp in current.items():
            if key not in desired:
                await session.delete(rp)

        result[definition.slug] = role
        log.info("role_seeded", slug=definition.slug, grants=len(desired))

    await session.flush()
    return result
