"""Organization (tenant) settings."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import Authorized, require
from app.core.errors import NotFound
from app.models.organization import Organization
from app.permissions.registry import Action, Resource, Scope
from app.schemas.common import ErrorResponse
from app.schemas.organization import OrganizationRead, OrganizationUpdate
from app.services import audit

router = APIRouter(
    prefix="/organization",
    tags=["organization"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
    },
)

AUDITED_FIELDS = ("name", "slug", "is_active", "settings")


async def _own_org(auth: Authorized) -> Organization:
    if auth.organization_id is None:
        raise NotFound("This account is not attached to an organization.")
    org = await auth.db.scalar(select(Organization).where(Organization.id == auth.organization_id))
    if org is None:
        raise NotFound("Organization not found.")
    return org


@router.get("", response_model=OrganizationRead, summary="Read your organization")
async def read_organization(
    auth: Annotated[
        Authorized, require(Resource.ORGANIZATION, Action.READ, min_scope=Scope.ORGANIZATION)
    ],
) -> Organization:
    return await _own_org(auth)


@router.patch("", response_model=OrganizationRead, summary="Update organization settings")
async def update_organization(
    payload: OrganizationUpdate,
    auth: Annotated[
        Authorized, require(Resource.ORGANIZATION, Action.MANAGE, min_scope=Scope.ORGANIZATION)
    ],
) -> Organization:
    org = await _own_org(auth)
    before = audit.snapshot(org, AUDITED_FIELDS)

    if payload.name is not None:
        org.name = payload.name
    if payload.settings is not None:
        # Merge rather than replace, so a client that knows about three settings
        # keys cannot wipe a fourth it has never heard of.
        org.settings = {**(org.settings or {}), **payload.settings}

    await audit.record(
        auth.db,
        action="organization.updated",
        resource_type="organization",
        resource_id=org.id,
        organization_id=org.id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(org, AUDITED_FIELDS),
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    await auth.db.refresh(org)
    return org
