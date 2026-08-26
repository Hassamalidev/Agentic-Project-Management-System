"""User management.

Every route declares the permission it needs via ``require(...)``; the handler
then narrows its query by the scope that check returned. A Super Admin
(``Scope.ALL``) sees every organization, an Admin (``Scope.ORGANIZATION``) sees
only their own, and there is no third code path.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import (
    Authorized,
    CurrentPrincipal,
    PaginationDep,
    require,
    require_verified_email,
)
from app.core.config import settings
from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationError
from app.models.rbac import Role, UserRole
from app.models.token import VerificationPurpose
from app.models.user import User, UserStatus
from app.permissions.registry import Action, Resource, Scope
from app.schemas.common import ErrorResponse, MessageResponse, Page
from app.schemas.user import (
    ProfileUpdateRequest,
    UserInviteRequest,
    UserInviteResponse,
    UserRead,
    UserRolesUpdateRequest,
    UserStatusUpdateRequest,
    UserUpdateRequest,
)
from app.services import audit
from app.services import auth as auth_service
from app.services import email as email_service

log = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/users",
    tags=["users"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
        404: {"model": ErrorResponse, "description": "Not found"},
    },
)

AUDITED_USER_FIELDS = (
    "email",
    "full_name",
    "job_title",
    "timezone",
    "status",
    "is_email_verified",
    "organization_id",
)


def _scoped_user_query(auth: Authorized):
    """Base SELECT restricted to what this principal is allowed to see."""
    stmt = select(User).options(selectinload(User.roles))
    if auth.scope != Scope.ALL:
        # Below ALL scope, a caller can only ever address their own tenant. A
        # platform account with no organization would match nothing, which is
        # the correct fail-closed behaviour.
        stmt = stmt.where(User.organization_id == auth.organization_id)
    return stmt


async def _load_user_in_scope(auth: Authorized, user_id: uuid.UUID) -> User:
    user = await auth.db.scalar(_scoped_user_query(auth).where(User.id == user_id))
    if user is None:
        # 404 rather than 403 so the endpoint cannot be used to probe which user
        # ids exist in other organizations.
        raise NotFound("User not found.")
    return user


# ---------------------------------------------------------------------------
# Self-service (any authenticated user)
# ---------------------------------------------------------------------------
@router.get("/me", response_model=UserRead, summary="Your own profile")
async def read_own_profile(principal: CurrentPrincipal) -> User:
    return principal.user


@router.patch("/me", response_model=UserRead, summary="Update your own profile")
async def update_own_profile(payload: ProfileUpdateRequest, principal: CurrentPrincipal) -> User:
    user = principal.user
    before = audit.snapshot(user, AUDITED_USER_FIELDS + ("avatar_url",))

    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(user, field, value)

    await audit.record(
        principal.db,
        action="user.profile_updated",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        actor_email=user.email,
        before=before,
        after=audit.snapshot(user, AUDITED_USER_FIELDS + ("avatar_url",)),
        ip_address=principal.meta.ip_address,
        user_agent=principal.meta.user_agent,
        request_id=principal.meta.request_id,
    )
    await principal.commit()
    return user


# ---------------------------------------------------------------------------
# Directory
# ---------------------------------------------------------------------------
@router.get("", response_model=Page[UserRead], summary="List users")
async def list_users(
    pagination: PaginationDep,
    auth: Annotated[Authorized, require(Resource.USER, Action.LIST, min_scope=Scope.ORGANIZATION)],
    search: Annotated[str | None, Query(max_length=200, description="Match name or email.")] = None,
    status_filter: Annotated[UserStatus | None, Query(alias="status")] = None,
    role: Annotated[str | None, Query(description="Filter by role slug.")] = None,
    organization_id: Annotated[
        uuid.UUID | None,
        Query(description="Super Admin only: restrict to one organization."),
    ] = None,
) -> Page[UserRead]:
    stmt = _scoped_user_query(auth)

    if organization_id is not None:
        if auth.scope != Scope.ALL:
            raise PermissionDenied("Cross-organization filtering requires platform scope.")
        stmt = stmt.where(User.organization_id == organization_id)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(pattern), User.email.ilike(pattern)))
    if status_filter:
        stmt = stmt.where(User.status == status_filter)
    if role:
        stmt = stmt.where(
            User.id.in_(
                select(UserRole.user_id)
                .join(Role, Role.id == UserRole.role_id)
                .where(Role.slug == role)
            )
        )

    total = await auth.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = (
        await auth.db.scalars(
            stmt.order_by(User.full_name).limit(pagination.limit).offset(pagination.offset)
        )
    ).all()

    return Page[UserRead](
        items=[UserRead.model_validate(u) for u in rows],
        total=total or 0,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/{user_id}", response_model=UserRead, summary="Read one user")
async def read_user(
    user_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.USER, Action.READ, min_scope=Scope.ORGANIZATION)],
) -> User:
    return await _load_user_in_scope(auth, user_id)


# ---------------------------------------------------------------------------
# Administration
# ---------------------------------------------------------------------------
@router.post(
    "/invite",
    response_model=UserInviteResponse,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
    summary="Invite a user into the organization",
    responses={409: {"model": ErrorResponse, "description": "Email already registered"}},
)
async def invite_user(
    payload: UserInviteRequest,
    background: BackgroundTasks,
    auth: Annotated[
        Authorized, require(Resource.USER, Action.CREATE, min_scope=Scope.ORGANIZATION)
    ],
    _verified: Annotated[object, Depends(require_verified_email)],
) -> UserInviteResponse:
    email = auth_service.normalize_email(payload.email)
    org_id = auth.organization_id
    if org_id is None:
        raise ValidationError(
            "A platform account must select an organization before inviting users.",
            code="organization_required",
        )

    # Emails are globally unique, so this has to look across tenants: RLS would
    # otherwise hide a collision in another organization and the INSERT would
    # fail with an opaque constraint error instead of this message.
    if await auth_service.email_exists_anywhere(
        auth.db,
        email,
        restore_organization_id=org_id,
        restore_bypass=auth.is_platform_admin,
    ):
        raise Conflict("That email address is already registered.", code="email_taken")

    roles = await _resolve_assignable_roles(auth, payload.role_slugs)

    user = User(
        organization_id=org_id,
        email=email,
        password_hash=None,  # set by the invitee when they accept
        full_name=payload.full_name.strip(),
        job_title=payload.job_title,
        status=UserStatus.PENDING_INVITE,
        is_email_verified=False,
    )
    auth.db.add(user)
    await auth.db.flush()

    for role in roles:
        auth.db.add(UserRole(user_id=user.id, role_id=role.id, granted_by_user_id=auth.user.id))

    token = await auth_service.create_verification_token(
        auth.db, user=user, purpose=VerificationPurpose.INVITE
    )

    await audit.record(
        auth.db,
        action="user.invited",
        resource_type="user",
        resource_id=user.id,
        organization_id=org_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={
            "email": user.email,
            "full_name": user.full_name,
            "roles": [r.slug for r in roles],
        },
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    await auth.db.refresh(user, attribute_names=["roles"])

    org_name = auth.user.organization.name if auth.user.organization else "your team"
    background.add_task(
        email_service.send_email,
        email_service.invite_email(
            to=user.email,
            full_name=user.full_name,
            token=token,
            organization_name=org_name,
            inviter_name=auth.user.full_name,
        ),
    )
    log.info("user_invited", email=user.email, roles=[r.slug for r in roles])

    # Where nothing can be delivered, hand the link back to the administrator who
    # asked for the invitation so they can pass it on themselves. Otherwise a
    # deployment without a mail provider can create accounts but never activate
    # one, which makes the whole invitation flow a dead end.
    return UserInviteResponse(
        **UserRead.model_validate(user).model_dump(),
        invite_url=None if settings.email_configured else email_service.invite_link(token),
    )


@router.patch("/{user_id}", response_model=UserRead, summary="Update a user's profile fields")
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    auth: Annotated[
        Authorized, require(Resource.USER, Action.UPDATE, min_scope=Scope.ORGANIZATION)
    ],
) -> User:
    user = await _load_user_in_scope(auth, user_id)
    before = audit.snapshot(user, AUDITED_USER_FIELDS)

    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(user, field, value)

    await audit.record(
        auth.db,
        action="user.updated",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(user, AUDITED_USER_FIELDS),
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return user


@router.patch(
    "/{user_id}/status",
    response_model=UserRead,
    summary="Suspend, reactivate or deactivate a user",
)
async def update_user_status(
    user_id: uuid.UUID,
    payload: UserStatusUpdateRequest,
    auth: Annotated[
        Authorized, require(Resource.USER, Action.MANAGE, min_scope=Scope.ORGANIZATION)
    ],
) -> User:
    user = await _load_user_in_scope(auth, user_id)
    if user.id == auth.user.id:
        raise ValidationError(
            "You cannot change your own account status.", code="self_modification"
        )
    if payload.status == UserStatus.PENDING_INVITE:
        raise ValidationError(
            "An account cannot be moved back to the pending-invite state.",
            code="invalid_transition",
        )

    before = audit.snapshot(user, AUDITED_USER_FIELDS)
    user.status = payload.status

    revoked = 0
    if payload.status in (UserStatus.SUSPENDED, UserStatus.DEACTIVATED):
        # Losing access has to be immediate, so live sessions die with the status
        # change rather than lingering until the refresh token expires.
        revoked = await auth_service.revoke_all_sessions(
            auth.db, user_id=user.id, reason=f"status_{payload.status.value}"
        )

    await audit.record(
        auth.db,
        action="user.status_changed",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(user, AUDITED_USER_FIELDS),
        context={"reason": payload.reason, "sessions_revoked": revoked},
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return user


@router.patch(
    "/{user_id}/roles",
    response_model=UserRead,
    summary="Replace a user's role assignments",
)
async def update_user_roles(
    user_id: uuid.UUID,
    payload: UserRolesUpdateRequest,
    auth: Annotated[
        Authorized, require(Resource.ROLE, Action.ASSIGN, min_scope=Scope.ORGANIZATION)
    ],
) -> User:
    user = await _load_user_in_scope(auth, user_id)
    if user.id == auth.user.id:
        # Otherwise an Admin can drop their own admin role and lock the whole
        # organization out of user management.
        raise ValidationError("You cannot change your own roles.", code="self_modification")

    roles = await _resolve_assignable_roles(auth, payload.role_slugs)
    before_slugs = sorted(r.slug for r in user.roles)

    existing = (await auth.db.scalars(select(UserRole).where(UserRole.user_id == user.id))).all()
    for link in existing:
        await auth.db.delete(link)
    await auth.db.flush()

    for role in roles:
        auth.db.add(UserRole(user_id=user.id, role_id=role.id, granted_by_user_id=auth.user.id))

    await audit.record(
        auth.db,
        action="user.roles_changed",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"roles": before_slugs},
        after={"roles": sorted(r.slug for r in roles)},
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    await auth.db.refresh(user, attribute_names=["roles"])
    log.info("user_roles_changed", user=user.email, roles=[r.slug for r in roles])
    return user


@router.delete(
    "/{user_id}",
    response_model=MessageResponse,
    summary="Deactivate a user (soft delete)",
)
async def deactivate_user(
    user_id: uuid.UUID,
    auth: Annotated[
        Authorized, require(Resource.USER, Action.DELETE, min_scope=Scope.ORGANIZATION)
    ],
) -> MessageResponse:
    """Soft delete only.

    A hard DELETE would cascade the user's audit rows to NULL actors and orphan
    every task they ever touched. Deactivation preserves history while removing
    access, which is what "delete this user" actually needs to mean in a system
    that has an audit trail.
    """
    user = await _load_user_in_scope(auth, user_id)
    if user.id == auth.user.id:
        raise ValidationError("You cannot delete your own account.", code="self_modification")
    if user.status == UserStatus.DEACTIVATED:
        return MessageResponse(message="User is already deactivated.")

    before = audit.snapshot(user, AUDITED_USER_FIELDS)
    user.status = UserStatus.DEACTIVATED
    revoked = await auth_service.revoke_all_sessions(
        auth.db, user_id=user.id, reason="user_deactivated"
    )

    await audit.record(
        auth.db,
        action="user.deactivated",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(user, AUDITED_USER_FIELDS),
        context={"sessions_revoked": revoked},
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return MessageResponse(message="User deactivated and signed out of all sessions.")


async def _resolve_assignable_roles(auth: Authorized, slugs: list[str]) -> list[Role]:
    """Look up roles by slug and refuse any the caller may not hand out."""
    if not slugs:
        return []

    unique = list(dict.fromkeys(slugs))
    stmt = select(Role).where(
        Role.slug.in_(unique),
        or_(Role.organization_id.is_(None), Role.organization_id == auth.organization_id),
    )
    roles = (await auth.db.scalars(stmt)).all()

    found = {r.slug for r in roles}
    if missing := [s for s in unique if s not in found]:
        raise ValidationError(
            f"Unknown role(s): {', '.join(missing)}.",
            code="unknown_role",
            details={"unknown_roles": missing},
        )

    # Privilege-escalation guard: only a principal that already operates at
    # platform scope may hand out a platform role.
    if not auth.is_platform_admin:
        if platform := [r.slug for r in roles if r.is_platform_role]:
            raise PermissionDenied(
                f"Platform-level role(s) cannot be assigned: {', '.join(platform)}.",
                details={"platform_roles": platform},
            )
    return list(roles)
