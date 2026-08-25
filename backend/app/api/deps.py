"""FastAPI dependencies: request metadata, sessions, authentication, authorization.

The authorization entry point is :func:`require`, used as a route dependency:

    @router.patch("/{user_id}/roles")
    async def update_roles(
        auth: Annotated[Authorized, Depends(require(Resource.ROLE, Action.ASSIGN))],
    ) -> ...

The route declares *what* is needed; the dependency answers *at what scope*; the
handler narrows its query by ``auth.scope``. Nothing about this is optional or
UI-side - an unauthenticated or under-privileged caller never reaches the body.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import apply_tenant_context, get_db
from app.core.errors import AuthenticationError, PermissionDenied
from app.core.middleware import client_ip
from app.core.security import decode_access_token, utcnow
from app.models.token import RefreshToken
from app.models.user import User
from app.permissions.checker import EffectivePermissions, load_effective_permissions
from app.permissions.registry import SCOPE_RANK, Action, Resource, Scope
from app.services.auth import RequestMeta, get_user_by_id

# auto_error=False so a missing header produces our JSON error envelope rather
# than FastAPI's default {"detail": ...} shape.
bearer_scheme = HTTPBearer(auto_error=False, description="Access token from /auth/login")


def get_request_meta(request: Request) -> RequestMeta:
    return RequestMeta(
        ip_address=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        request_id=getattr(request.state, "request_id", None),
    )


RequestMetaDep = Annotated[RequestMeta, Depends(get_request_meta)]


async def get_unscoped_db(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AsyncIterator[AsyncSession]:
    """A session that can read across tenants.

    Used only by the unauthenticated auth endpoints, which must look a user up by
    email before any organization is known. Every such route is in
    ``app.api.v1.auth`` and nowhere else.
    """
    await apply_tenant_context(session, organization_id=None, bypass_rls=True)
    yield session


UnscopedDb = Annotated[AsyncSession, Depends(get_unscoped_db)]


async def commit_unscoped(session: AsyncSession) -> None:
    """Commit on an unscoped session, then restore the cross-tenant context.

    See :meth:`Principal.commit` for why re-application is necessary.
    """
    await session.commit()
    await apply_tenant_context(session, organization_id=None, bypass_rls=True)


@dataclass(slots=True)
class Principal:
    """The authenticated caller plus everything authorization needs about them."""

    user: User
    permissions: EffectivePermissions
    meta: RequestMeta
    session_id: uuid.UUID | None
    db: AsyncSession

    @property
    def organization_id(self) -> uuid.UUID | None:
        return self.user.organization_id

    @property
    def is_platform_admin(self) -> bool:
        return self.permissions.is_platform_admin

    async def commit(self) -> None:
        """Commit, then re-apply this principal's tenant scope.

        The ``app.current_org`` / ``app.bypass_rls`` variables are set with
        ``set_config(..., is_local => true)``, i.e. transaction-local. That is
        required for Neon's pooled endpoint, which is transaction-mode PgBouncer
        and may hand the server connection to a different client between
        transactions - a session-level setting could leak across tenants there.

        The consequence is that COMMIT clears them. A query issued after a
        commit in the same request would run with no tenant context and, because
        RLS fails closed, see nothing at all. So: always commit through here,
        never ``principal.db.commit()``.
        """
        await self.db.commit()
        await apply_tenant_context(
            self.db,
            organization_id=self.user.organization_id,
            bypass_rls=self.permissions.is_platform_admin,
        )


async def get_principal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    meta: RequestMetaDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> Principal:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Missing bearer token.", code="not_authenticated")

    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Malformed token subject.", code="token_invalid") from exc

    # Bounded escape hatch: the user row must be read before we know whether the
    # principal is tenant-scoped or platform-level. The context is immediately
    # narrowed below, before any handler runs.
    await apply_tenant_context(session, organization_id=None, bypass_rls=True)
    user = await get_user_by_id(session, user_id)

    if user is None:
        raise AuthenticationError("Account no longer exists.", code="account_missing")
    if not user.is_active:
        raise AuthenticationError("Account is not active.", code="account_inactive")
    if user.organization is not None and not user.organization.is_active:
        raise AuthenticationError("Organization is deactivated.", code="organization_inactive")

    # The token's org claim must still match the account. If an operator moved a
    # user between organizations, their outstanding tokens stop working rather
    # than silently addressing the wrong tenant.
    claim_org = payload.get("org")
    actual_org = str(user.organization_id) if user.organization_id else None
    if claim_org != actual_org:
        raise AuthenticationError(
            "Session no longer matches this account. Please sign in again.",
            code="token_stale",
        )

    session_id: uuid.UUID | None = None
    if sid := payload.get("sid"):
        try:
            session_id = uuid.UUID(sid)
        except ValueError:
            session_id = None

    # Access tokens are short-lived but still bearer credentials. Without this
    # check, logging out or resetting a password would leave the current access
    # token usable until it expired - so "sign out everywhere" would not be
    # true. One indexed lookup on (family_id, revoked_at) makes revocation
    # immediate for access tokens too.
    if session_id is not None:
        live = await session.scalar(
            select(RefreshToken.id)
            .where(
                RefreshToken.family_id == session_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > utcnow(),
            )
            .limit(1)
        )
        if live is None:
            raise AuthenticationError(
                "This session has ended. Please sign in again.", code="session_revoked"
            )

    permissions = await load_effective_permissions(
        session, user_id=user.id, organization_id=user.organization_id
    )

    # Narrow the database session to exactly this principal's reach for the rest
    # of the request. A Super Admin keeps cross-tenant read access; everyone else
    # is pinned to their own organization at the Postgres level.
    await apply_tenant_context(
        session,
        organization_id=user.organization_id,
        bypass_rls=permissions.is_platform_admin,
    )

    request.state.user_id = str(user.id)
    return Principal(
        user=user, permissions=permissions, meta=meta, session_id=session_id, db=session
    )


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


@dataclass(slots=True)
class Authorized:
    """A principal that has passed a specific permission check."""

    principal: Principal
    scope: Scope
    resource: Resource
    action: Action

    @property
    def user(self) -> User:
        return self.principal.user

    @property
    def db(self) -> AsyncSession:
        return self.principal.db

    @property
    def meta(self) -> RequestMeta:
        return self.principal.meta

    @property
    def permissions(self) -> EffectivePermissions:
        return self.principal.permissions

    @property
    def organization_id(self) -> uuid.UUID | None:
        return self.principal.organization_id

    @property
    def is_platform_admin(self) -> bool:
        return self.principal.is_platform_admin

    def at_least(self, scope: Scope) -> bool:
        return SCOPE_RANK[self.scope] >= SCOPE_RANK[scope]

    async def commit(self) -> None:
        """Commit and restore tenant scoping. See :meth:`Principal.commit`."""
        await self.principal.commit()


def require(resource: Resource, action: Action, *, min_scope: Scope = Scope.OWN) -> object:
    """Build a route dependency enforcing one permission.

    ``min_scope`` is the narrowest scope that still permits the operation.
    ``user:create`` is meaningless below ORGANIZATION scope, so that route asks
    for it explicitly; ``task:update`` is meaningful at ASSIGNED, so it does not.
    """

    async def _dependency(principal: CurrentPrincipal) -> Authorized:
        scope = principal.permissions.scope_for(resource, action)
        if SCOPE_RANK[scope] < SCOPE_RANK[min_scope]:
            raise PermissionDenied(
                f"This action requires the '{resource}:{action}' permission.",
                details={
                    "required_permission": f"{resource}:{action}",
                    "required_scope": str(min_scope),
                    "granted_scope": str(scope),
                },
            )
        return Authorized(principal=principal, scope=scope, resource=resource, action=action)

    return Depends(_dependency)


def require_verified_email(principal: CurrentPrincipal) -> Principal:
    """Gate actions that reach outside the system (sending invites, mainly)."""
    if not principal.user.is_email_verified:
        raise PermissionDenied(
            "Verify your email address before performing this action.",
            code="email_unverified",
        )
    return principal


@dataclass(slots=True)
class Pagination:
    limit: int
    offset: int


def get_pagination(
    limit: Annotated[int, Query(ge=1, le=100, description="Page size (max 100).")] = 25,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
) -> Pagination:
    return Pagination(limit=limit, offset=offset)


PaginationDep = Annotated[Pagination, Depends(get_pagination)]
