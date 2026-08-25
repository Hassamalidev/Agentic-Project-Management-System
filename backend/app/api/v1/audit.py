"""Audit log read API. There is no write endpoint - the log is append-only."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import Authorized, PaginationDep, require
from app.core.errors import PermissionDenied
from app.models.audit import AuditLog
from app.permissions.registry import Action, Resource, Scope
from app.schemas.audit import AuditLogRead
from app.schemas.common import ErrorResponse, Page

router = APIRouter(
    prefix="/audit-logs",
    tags=["audit"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
    },
)


@router.get("", response_model=Page[AuditLogRead], summary="Search the audit trail")
async def list_audit_logs(
    pagination: PaginationDep,
    auth: Annotated[
        Authorized, require(Resource.AUDIT_LOG, Action.LIST, min_scope=Scope.ORGANIZATION)
    ],
    action: Annotated[
        str | None, Query(max_length=120, description="Exact event name, e.g. 'user.invited'.")
    ] = None,
    action_prefix: Annotated[
        str | None, Query(max_length=64, description="Event family, e.g. 'auth.'.")
    ] = None,
    actor_user_id: Annotated[uuid.UUID | None, Query()] = None,
    resource_type: Annotated[str | None, Query(max_length=64)] = None,
    resource_id: Annotated[str | None, Query(max_length=64)] = None,
    since: Annotated[
        datetime | None, Query(description="Inclusive lower bound on created_at.")
    ] = None,
    until: Annotated[
        datetime | None, Query(description="Exclusive upper bound on created_at.")
    ] = None,
    organization_id: Annotated[
        uuid.UUID | None, Query(description="Super Admin only: read another tenant's trail.")
    ] = None,
) -> Page[AuditLogRead]:
    stmt = select(AuditLog)

    if auth.scope != Scope.ALL:
        stmt = stmt.where(AuditLog.organization_id == auth.organization_id)
    elif organization_id is not None:
        stmt = stmt.where(AuditLog.organization_id == organization_id)
    if organization_id is not None and auth.scope != Scope.ALL:
        raise PermissionDenied("Cross-organization audit access requires platform scope.")

    if action:
        stmt = stmt.where(AuditLog.action == action)
    if action_prefix:
        stmt = stmt.where(AuditLog.action.startswith(action_prefix))
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditLog.resource_id == resource_id)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at < until)

    total = await auth.db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (
        await auth.db.scalars(
            stmt.order_by(AuditLog.created_at.desc())
            .limit(pagination.limit)
            .offset(pagination.offset)
        )
    ).all()

    return Page[AuditLogRead](
        items=[AuditLogRead.model_validate(r) for r in rows],
        total=total or 0,
        limit=pagination.limit,
        offset=pagination.offset,
    )
