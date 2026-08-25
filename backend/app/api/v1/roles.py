"""Role and permission administration.

This is the module that makes the RBAC design pay off: an Admin can compose a
new role out of the registered permission vocabulary and it takes effect on the
next request, with no deploy and no code change.

Two escalation guards apply to every write here:

1. You cannot grant a permission you do not hold yourself, at a scope wider than
   your own. Without this, ``role:create`` would be equivalent to Super Admin.
2. Built-in roles are read-only. Editing the shared ``admin`` role would change
   it for every tenant on the deployment; cloning is the supported path.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, status
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import selectinload

from app.api.deps import Authorized, require
from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationError
from app.models.rbac import Permission as PermissionModel
from app.models.rbac import Role, RolePermission, UserRole
from app.permissions.registry import (
    PERMISSIONS_BY_KEY,
    ROLE_DEFINITIONS,
    SCOPE_RANK,
    Action,
    Resource,
    Scope,
)
from app.schemas.common import ErrorResponse, MessageResponse, Page
from app.schemas.rbac import (
    GrantInput,
    GrantSpec,
    PermissionMatrixRow,
    PermissionRead,
    RoleCreateRequest,
    RoleRead,
    RoleUpdateRequest,
)
from app.services import audit

log = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/roles",
    tags=["roles"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
    },
)


def _to_read(role: Role) -> RoleRead:
    return RoleRead(
        id=role.id,
        organization_id=role.organization_id,
        slug=role.slug,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        is_platform_role=role.is_platform_role,
        created_at=role.created_at,
        grants=[
            GrantSpec(permission=rp.permission.key, scope=rp.scope)
            for rp in sorted(role.permissions, key=lambda rp: rp.permission.key)
        ],
    )


def _visible_roles_query(auth: Authorized):
    stmt = select(Role).options(
        selectinload(Role.permissions).selectinload(RolePermission.permission)
    )
    if auth.scope == Scope.ALL:
        return stmt
    # Built-in roles (organization_id IS NULL) are shared by every tenant, plus
    # whatever custom roles this organization has defined.
    return stmt.where(
        or_(Role.organization_id.is_(None), Role.organization_id == auth.organization_id)
    )


def _assert_can_grant(auth: Authorized, grants: list[GrantInput]) -> None:
    """Refuse grants that would hand out more than the caller holds."""
    if auth.is_platform_admin:
        return

    offending: list[dict[str, str]] = []
    for grant in grants:
        permission = PERMISSIONS_BY_KEY[grant.permission]
        held = auth.permissions.scope_for(permission.resource, permission.action)
        if SCOPE_RANK[grant.scope] > SCOPE_RANK[held]:
            offending.append(
                {
                    "permission": grant.permission,
                    "requested_scope": str(grant.scope),
                    "your_scope": str(held),
                }
            )

    if offending:
        raise PermissionDenied(
            "A role cannot be granted permissions beyond your own.",
            code="privilege_escalation",
            details={"rejected_grants": offending},
        )


# ---------------------------------------------------------------------------
# Vocabulary and matrix (read-only, useful for building a role editor UI)
# ---------------------------------------------------------------------------
@router.get(
    "/permissions",
    response_model=list[PermissionRead],
    summary="Every permission the system recognises",
)
async def list_permissions(
    auth: Annotated[
        Authorized, require(Resource.PERMISSION, Action.LIST, min_scope=Scope.ORGANIZATION)
    ],
) -> list[PermissionRead]:
    rows = (
        await auth.db.scalars(
            select(PermissionModel).order_by(PermissionModel.resource, PermissionModel.action)
        )
    ).all()
    return [
        PermissionRead(
            id=p.id, resource=p.resource, action=p.action, key=p.key, description=p.description
        )
        for p in rows
    ]


@router.get(
    "/matrix",
    response_model=list[PermissionMatrixRow],
    summary="The built-in role x permission matrix",
)
async def permission_matrix(
    auth: Annotated[
        Authorized, require(Resource.PERMISSION, Action.READ, min_scope=Scope.ORGANIZATION)
    ],
) -> list[PermissionMatrixRow]:
    """Rendered from the code registry, not the database.

    This is the design artifact - what the built-in roles are *supposed* to be.
    Compare it against ``GET /roles`` to spot drift between the seeded matrix and
    what is actually in the database.
    """
    rows: dict[str, PermissionMatrixRow] = {}
    for permission in PERMISSIONS_BY_KEY.values():
        rows[permission.key] = PermissionMatrixRow(
            permission=permission.key,
            resource=permission.resource,
            action=permission.action,
            scopes_by_role={},
        )
    for definition in ROLE_DEFINITIONS:
        for permission, scope in definition.grants:
            rows[permission.key].scopes_by_role[definition.slug] = scope
    return sorted(rows.values(), key=lambda r: (r.resource, r.action))


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
@router.get("", response_model=Page[RoleRead], summary="List roles")
async def list_roles(
    auth: Annotated[Authorized, require(Resource.ROLE, Action.LIST, min_scope=Scope.ORGANIZATION)],
) -> Page[RoleRead]:
    stmt = _visible_roles_query(auth).order_by(Role.is_system.desc(), Role.name)
    roles = (await auth.db.scalars(stmt)).unique().all()
    items = [_to_read(r) for r in roles]
    return Page[RoleRead](items=items, total=len(items), limit=len(items), offset=0)


@router.get("/{role_id}", response_model=RoleRead, summary="Read one role")
async def read_role(
    role_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.ROLE, Action.READ, min_scope=Scope.ORGANIZATION)],
) -> RoleRead:
    role = await auth.db.scalar(_visible_roles_query(auth).where(Role.id == role_id))
    if role is None:
        raise NotFound("Role not found.")
    return _to_read(role)


@router.post(
    "",
    response_model=RoleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a custom role",
    responses={409: {"model": ErrorResponse, "description": "Slug already in use"}},
)
async def create_role(
    payload: RoleCreateRequest,
    auth: Annotated[
        Authorized, require(Resource.ROLE, Action.CREATE, min_scope=Scope.ORGANIZATION)
    ],
) -> RoleRead:
    if auth.organization_id is None:
        raise ValidationError(
            "A platform account must act within an organization to create roles.",
            code="organization_required",
        )
    _assert_can_grant(auth, payload.grants)

    clash = await auth.db.scalar(
        select(func.count())
        .select_from(Role)
        .where(
            Role.slug == payload.slug,
            or_(Role.organization_id.is_(None), Role.organization_id == auth.organization_id),
        )
    )
    if clash:
        raise Conflict(
            f"A role with the identifier '{payload.slug}' already exists.", code="slug_taken"
        )

    role = Role(
        organization_id=auth.organization_id,
        slug=payload.slug,
        name=payload.name,
        description=payload.description,
        is_system=False,
        is_platform_role=False,
    )
    auth.db.add(role)
    await auth.db.flush()
    await _replace_grants(auth, role, payload.grants)

    await audit.record(
        auth.db,
        action="role.created",
        resource_type="role",
        resource_id=role.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={
            "slug": role.slug,
            "name": role.name,
            "grants": {g.permission: g.scope.value for g in payload.grants},
        },
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()

    role = await auth.db.scalar(_visible_roles_query(auth).where(Role.id == role.id))
    log.info("role_created", slug=payload.slug, grants=len(payload.grants))
    return _to_read(role)  # type: ignore[arg-type]


@router.patch("/{role_id}", response_model=RoleRead, summary="Update a custom role")
async def update_role(
    role_id: uuid.UUID,
    payload: RoleUpdateRequest,
    auth: Annotated[
        Authorized, require(Resource.ROLE, Action.UPDATE, min_scope=Scope.ORGANIZATION)
    ],
) -> RoleRead:
    role = await _load_editable_role(auth, role_id)
    before = {
        "name": role.name,
        "description": role.description,
        "grants": {rp.permission.key: rp.scope.value for rp in role.permissions},
    }

    if payload.name is not None:
        role.name = payload.name
    if payload.description is not None:
        role.description = payload.description
    if payload.grants is not None:
        _assert_can_grant(auth, payload.grants)
        await _replace_grants(auth, role, payload.grants)

    await auth.db.flush()
    refreshed = await auth.db.scalar(_visible_roles_query(auth).where(Role.id == role.id))
    after = {
        "name": refreshed.name,  # type: ignore[union-attr]
        "description": refreshed.description,  # type: ignore[union-attr]
        "grants": {rp.permission.key: rp.scope.value for rp in refreshed.permissions},  # type: ignore[union-attr]
    }

    await audit.record(
        auth.db,
        action="role.updated",
        resource_type="role",
        resource_id=role.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=after,
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return _to_read(refreshed)  # type: ignore[arg-type]


@router.delete("/{role_id}", response_model=MessageResponse, summary="Delete a custom role")
async def delete_role(
    role_id: uuid.UUID,
    auth: Annotated[
        Authorized, require(Resource.ROLE, Action.DELETE, min_scope=Scope.ORGANIZATION)
    ],
) -> MessageResponse:
    role = await _load_editable_role(auth, role_id)

    assigned = await auth.db.scalar(
        select(func.count()).select_from(UserRole).where(UserRole.role_id == role.id)
    )
    if assigned:
        # Deleting would cascade the assignments away and silently strip those
        # users of access. Make the caller reassign first.
        raise Conflict(
            f"This role is still assigned to {assigned} user(s). Reassign them first.",
            code="role_in_use",
            details={"assigned_users": assigned},
        )

    await audit.record(
        auth.db,
        action="role.deleted",
        resource_type="role",
        resource_id=role.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={
            "slug": role.slug,
            "name": role.name,
            "grants": {rp.permission.key: rp.scope.value for rp in role.permissions},
        },
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.db.delete(role)
    await auth.commit()
    return MessageResponse(message=f"Role '{role.slug}' deleted.")


async def _load_editable_role(auth: Authorized, role_id: uuid.UUID) -> Role:
    role = await auth.db.scalar(_visible_roles_query(auth).where(Role.id == role_id))
    if role is None:
        raise NotFound("Role not found.")
    if role.is_system:
        raise PermissionDenied(
            "Built-in roles cannot be modified. Create a custom role instead.",
            code="system_role_immutable",
        )
    if role.organization_id != auth.organization_id and not auth.is_platform_admin:
        raise NotFound("Role not found.")
    return role


async def _replace_grants(auth: Authorized, role: Role, grants: list[GrantInput]) -> None:
    """Swap a role's entire grant set.

    Existing rows are queried rather than read off ``role.permissions``: a role
    created moments ago has that relationship unloaded, and touching it from
    async context raises MissingGreenlet instead of lazy-loading.
    """
    existing = (
        await auth.db.scalars(select(RolePermission).where(RolePermission.role_id == role.id))
    ).all()
    for row in existing:
        await auth.db.delete(row)
    await auth.db.flush()

    # Fetch only the permissions actually referenced, keyed on the
    # (resource, action) pair that backs the "resource:action" string.
    wanted = [tuple(g.permission.split(":", 1)) for g in grants]
    rows = (
        await auth.db.scalars(
            select(PermissionModel).where(
                tuple_(PermissionModel.resource, PermissionModel.action).in_(wanted)
            )
        )
    ).all()
    by_key = {p.key: p for p in rows}

    for grant in grants:
        permission = by_key.get(grant.permission)
        if permission is None:
            # The schema already validated against the code registry, so a miss
            # here means the database has not been seeded with the current
            # vocabulary - a deploy-order problem, not a client error.
            raise ValidationError(
                f"Permission '{grant.permission}' is registered in code but not "
                "present in the database. Run the seed command.",
                code="permission_not_seeded",
            )
        auth.db.add(RolePermission(role_id=role.id, permission_id=permission.id, scope=grant.scope))
    await auth.db.flush()
    log.debug("role_grants_replaced", role=role.slug, count=len(grants))
