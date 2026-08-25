"""Authentication and session lifecycle.

Everything that mints, rotates or destroys credentials lives here so the route
handlers stay thin and the security-relevant code is reviewable in one file.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import timedelta

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.db import apply_tenant_context
from app.core.errors import (
    AuthenticationError,
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    password_needs_rehash,
    utcnow,
    verify_password,
)
from app.models.organization import Organization
from app.models.rbac import Role, UserRole
from app.models.token import RefreshToken, VerificationPurpose, VerificationToken
from app.models.user import User, UserStatus
from app.permissions.checker import load_effective_permissions
from app.permissions.registry import ADMIN
from app.services import audit

log = structlog.get_logger(__name__)

# In-database lockout. Redis-backed rate limiting is not available on the free
# tier, so this is the credential-stuffing brake: N consecutive failures locks
# the account for a cooling-off window. Successful login resets the counter.
MAX_FAILED_ATTEMPTS = 8
LOCKOUT_MINUTES = 15


@dataclass(frozen=True, slots=True)
class RequestMeta:
    """The bits of the HTTP request that belong in the audit trail."""

    ip_address: str | None = None
    user_agent: str | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class IssuedSession:
    access_token: str
    access_expires_at: object
    refresh_token: str
    refresh_expires_at: object
    session_id: uuid.UUID


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def normalize_email(email: str) -> str:
    return email.strip().lower()


def slugify(value: str, *, max_length: int = 64) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    value = re.sub(r"-{2,}", "-", value)
    return value[:max_length] or "org"


async def _unique_org_slug(session: AsyncSession, base: str) -> str:
    slug = slugify(base)
    exists = await session.scalar(
        select(func.count()).select_from(Organization).where(Organization.slug == slug)
    )
    if not exists:
        return slug
    # Deterministic retry is fine here: signup volume on a free tier is low and
    # the unique index is the real guard against a race.
    for n in range(2, 100):
        candidate = f"{slug[:58]}-{n}"
        taken = await session.scalar(
            select(func.count()).select_from(Organization).where(Organization.slug == candidate)
        )
        if not taken:
            return candidate
    return f"{slug[:50]}-{uuid.uuid4().hex[:8]}"


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(
        select(User)
        .options(selectinload(User.roles), selectinload(User.organization))
        .where(User.email == normalize_email(email))
    )


async def email_exists_anywhere(
    session: AsyncSession,
    email: str,
    *,
    restore_organization_id: uuid.UUID | None,
    restore_bypass: bool = False,
) -> bool:
    """Is this address registered in *any* organization?

    Emails are globally unique, but an authenticated session is pinned to one
    tenant by RLS - which would hide a collision in another organization and
    turn a clear 409 into an opaque database constraint error. This briefly
    lifts the tenant scope and puts it straight back.
    """
    await apply_tenant_context(session, organization_id=None, bypass_rls=True)
    try:
        return bool(
            await session.scalar(
                select(func.count()).select_from(User).where(User.email == normalize_email(email))
            )
        )
    finally:
        await apply_tenant_context(
            session, organization_id=restore_organization_id, bypass_rls=restore_bypass
        )


async def load_roles(session: AsyncSession, user_id: uuid.UUID) -> list[Role]:
    """Read a user's roles with an explicit query.

    Never reach for ``user.roles`` in service code: a freshly constructed or
    recently refreshed instance has that relationship unloaded, and touching it
    from async context raises MissingGreenlet rather than lazy-loading.
    """
    return list(
        await session.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id)
            .order_by(Role.slug)
        )
    )


async def get_user_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.scalar(
        select(User)
        .options(selectinload(User.roles), selectinload(User.organization))
        .where(User.id == user_id)
    )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
async def register_organization(
    session: AsyncSession,
    *,
    organization_name: str,
    organization_slug: str | None,
    full_name: str,
    email: str,
    password: str,
    meta: RequestMeta,
) -> tuple[User, Organization, str]:
    """Create an organization plus its first Admin. Returns the raw verify token.

    The account is created ACTIVE but unverified: locking a brand-new owner out
    of their own empty organization until an email round-trip completes is a bad
    first experience, and there is nothing sensitive inside yet. Verification is
    still required before invites can be sent - see the route layer.
    """
    email = normalize_email(email)

    if await session.scalar(select(func.count()).select_from(User).where(User.email == email)):
        # Signup is public, so this does leak that an address is registered.
        # The alternative - pretending to succeed - strands the real owner with
        # an account they cannot access. Accepting the disclosure here.
        raise Conflict("An account with that email address already exists.", code="email_taken")

    slug = organization_slug or await _unique_org_slug(session, organization_name)
    if organization_slug:
        taken = await session.scalar(
            select(func.count()).select_from(Organization).where(Organization.slug == slug)
        )
        if taken:
            raise Conflict("That organization identifier is already in use.", code="slug_taken")

    org = Organization(name=organization_name.strip(), slug=slug)
    session.add(org)
    await session.flush()

    user = User(
        organization_id=org.id,
        email=email,
        password_hash=hash_password(password),
        full_name=full_name.strip(),
        status=UserStatus.ACTIVE,
        is_email_verified=False,
    )
    session.add(user)
    await session.flush()

    admin_role = await session.scalar(
        select(Role).where(Role.slug == ADMIN, Role.organization_id.is_(None))
    )
    if admin_role is None:  # pragma: no cover - seeding failure
        raise RuntimeError("Built-in 'admin' role is missing. Run the seed command.")
    session.add(UserRole(user_id=user.id, role_id=admin_role.id))

    raw_token = await create_verification_token(
        session, user=user, purpose=VerificationPurpose.EMAIL_VERIFICATION
    )

    await audit.record(
        session,
        action="organization.registered",
        resource_type="organization",
        resource_id=org.id,
        organization_id=org.id,
        actor_user_id=user.id,
        actor_email=user.email,
        after={"name": org.name, "slug": org.slug, "owner_email": user.email},
        ip_address=meta.ip_address,
        user_agent=meta.user_agent,
        request_id=meta.request_id,
        only_changes=False,
    )
    return user, org, raw_token


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
async def authenticate(
    session: AsyncSession, *, email: str, password: str, meta: RequestMeta
) -> User:
    """Verify credentials, or raise. Never reveals which half was wrong."""
    generic = AuthenticationError("Email or password is incorrect.", code="invalid_credentials")
    user = await get_user_by_email(session, email)

    if user is None:
        # Still burn the hashing time so a missing account is not measurably
        # faster than a wrong password.
        verify_password(password, None)
        await audit.record(
            session,
            action="auth.login_failed",
            resource_type="user",
            actor_email=normalize_email(email),
            actor_label="anonymous",
            context={"reason": "unknown_email"},
            ip_address=meta.ip_address,
            user_agent=meta.user_agent,
            request_id=meta.request_id,
            only_changes=False,
        )
        raise generic

    now = utcnow()
    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds() // 60) + 1
        raise AuthenticationError(
            f"Account temporarily locked after repeated failed sign-ins. "
            f"Try again in {remaining} minute(s).",
            code="account_locked",
        )

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts += 1
        reason = "bad_password"
        if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
            reason = "locked_out"
        await audit.record(
            session,
            action="auth.login_failed",
            resource_type="user",
            resource_id=user.id,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            actor_email=user.email,
            context={"reason": reason},
            ip_address=meta.ip_address,
            user_agent=meta.user_agent,
            request_id=meta.request_id,
            only_changes=False,
        )
        raise generic

    if user.status == UserStatus.PENDING_INVITE:
        raise AuthenticationError(
            "This invitation has not been accepted yet. Use the link in your invite email.",
            code="invite_pending",
        )
    if user.status in (UserStatus.SUSPENDED, UserStatus.DEACTIVATED):
        raise AuthenticationError(
            "This account is not active. Contact your administrator.", code="account_inactive"
        )
    if user.organization is not None and not user.organization.is_active:
        raise AuthenticationError(
            "This organization has been deactivated.", code="organization_inactive"
        )

    # Transparently upgrade the stored hash if the Argon2 cost parameters have
    # been raised since this password was set.
    if user.password_hash and password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        log.info("password_hash_upgraded", user_id=str(user.id))

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    return user


# ---------------------------------------------------------------------------
# Sessions (refresh token family with reuse detection)
# ---------------------------------------------------------------------------
async def issue_session(
    session: AsyncSession,
    *,
    user: User,
    meta: RequestMeta,
    family_id: uuid.UUID | None = None,
    replaces: RefreshToken | None = None,
) -> IssuedSession:
    family = family_id or uuid.uuid4()
    raw_refresh = generate_opaque_token()
    refresh_expires = utcnow() + timedelta(days=settings.refresh_token_ttl_days)

    row = RefreshToken(
        user_id=user.id,
        family_id=family,
        token_hash=hash_opaque_token(raw_refresh),
        expires_at=refresh_expires,
        user_agent=meta.user_agent[:400] if meta.user_agent else None,
        ip_address=meta.ip_address,
    )
    session.add(row)
    await session.flush()

    if replaces is not None:
        replaces.replaced_by_id = row.id

    access_token, access_expires = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        email=user.email,
        role_slugs=[r.slug for r in await load_roles(session, user.id)],
        session_id=family,
    )
    return IssuedSession(
        access_token=access_token,
        access_expires_at=access_expires,
        refresh_token=raw_refresh,
        refresh_expires_at=refresh_expires,
        session_id=family,
    )


async def rotate_refresh_token(
    session: AsyncSession, *, raw_token: str, meta: RequestMeta
) -> tuple[User, IssuedSession]:
    """Exchange a refresh token for a new pair, detecting replay.

    A token presented after it has already been rotated means one of two things:
    the client raced itself, or someone replayed a stolen token. We cannot tell
    them apart, so the entire family is revoked and the user signs in again.
    """
    token_hash = hash_opaque_token(raw_token)
    row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))

    if row is None:
        raise AuthenticationError("Session is no longer valid.", code="refresh_invalid")

    if row.revoked_at is not None:
        await _revoke_family(session, family_id=row.family_id, reason="reuse_detected")
        await audit.record(
            session,
            action="auth.refresh_reuse_detected",
            resource_type="refresh_token",
            resource_id=row.id,
            actor_user_id=row.user_id,
            context={"family_id": str(row.family_id)},
            ip_address=meta.ip_address,
            user_agent=meta.user_agent,
            request_id=meta.request_id,
            only_changes=False,
        )
        log.warning("refresh_token_reuse", user_id=str(row.user_id), family=str(row.family_id))
        raise AuthenticationError(
            "Session was invalidated for security reasons. Please sign in again.",
            code="refresh_reuse_detected",
        )

    if row.expires_at <= utcnow():
        raise AuthenticationError("Session has expired.", code="refresh_expired")

    user = await get_user_by_id(session, row.user_id)
    if user is None or not user.is_active:
        await _revoke_family(session, family_id=row.family_id, reason="user_inactive")
        raise AuthenticationError("Account is no longer active.", code="account_inactive")

    row.revoked_at = utcnow()
    row.revoked_reason = "rotated"
    issued = await issue_session(
        session, user=user, meta=meta, family_id=row.family_id, replaces=row
    )
    return user, issued


async def revoke_session(session: AsyncSession, *, raw_token: str, reason: str = "logout") -> None:
    row = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(raw_token))
    )
    if row is None or row.revoked_at is not None:
        return  # Logout is idempotent; an unknown token is not an error.
    await _revoke_family(session, family_id=row.family_id, reason=reason)


async def revoke_all_sessions(session: AsyncSession, *, user_id: uuid.UUID, reason: str) -> int:
    rows = (
        await session.scalars(
            select(RefreshToken).where(
                RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    now = utcnow()
    for row in rows:
        row.revoked_at = now
        row.revoked_reason = reason
    return len(rows)


async def _revoke_family(session: AsyncSession, *, family_id: uuid.UUID, reason: str) -> None:
    rows = (
        await session.scalars(
            select(RefreshToken).where(
                RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    now = utcnow()
    for row in rows:
        row.revoked_at = now
        row.revoked_reason = reason


# ---------------------------------------------------------------------------
# Verification / reset / invite tokens
# ---------------------------------------------------------------------------
_TTL_BY_PURPOSE = {
    VerificationPurpose.EMAIL_VERIFICATION: lambda: timedelta(
        hours=settings.email_verify_ttl_hours
    ),
    VerificationPurpose.PASSWORD_RESET: lambda: timedelta(
        minutes=settings.password_reset_ttl_minutes
    ),
    VerificationPurpose.INVITE: lambda: timedelta(hours=settings.email_verify_ttl_hours),
}


async def create_verification_token(
    session: AsyncSession, *, user: User, purpose: VerificationPurpose
) -> str:
    """Invalidate any outstanding token for this purpose and mint a fresh one."""
    outstanding = (
        await session.scalars(
            select(VerificationToken).where(
                VerificationToken.user_id == user.id,
                VerificationToken.purpose == purpose,
                VerificationToken.consumed_at.is_(None),
            )
        )
    ).all()
    now = utcnow()
    for row in outstanding:
        row.consumed_at = now

    raw = generate_opaque_token()
    session.add(
        VerificationToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_opaque_token(raw),
            expires_at=now + _TTL_BY_PURPOSE[purpose](),
            sent_to_email=user.email,
        )
    )
    await session.flush()
    return raw


async def consume_verification_token(
    session: AsyncSession, *, raw_token: str, purpose: VerificationPurpose
) -> User:
    row = await session.scalar(
        select(VerificationToken).where(
            VerificationToken.token_hash == hash_opaque_token(raw_token),
            VerificationToken.purpose == purpose,
        )
    )
    invalid = ValidationError(
        "This link is invalid or has already been used.", code="token_invalid"
    )
    if row is None or row.consumed_at is not None:
        raise invalid
    if row.expires_at <= utcnow():
        raise ValidationError("This link has expired. Request a new one.", code="token_expired")

    user = await get_user_by_id(session, row.user_id)
    if user is None:
        raise invalid
    # The address changed after the token was issued - the outstanding token
    # must not validate the new address.
    if row.sent_to_email and row.sent_to_email != user.email:
        raise invalid

    row.consumed_at = utcnow()
    return user


async def verify_email(session: AsyncSession, *, raw_token: str, meta: RequestMeta) -> User:
    user = await consume_verification_token(
        session, raw_token=raw_token, purpose=VerificationPurpose.EMAIL_VERIFICATION
    )
    if user.is_email_verified:
        return user

    before = {"is_email_verified": False}
    user.is_email_verified = True
    user.email_verified_at = utcnow()
    if user.status == UserStatus.PENDING_INVITE and user.password_hash:
        user.status = UserStatus.ACTIVE

    await audit.record(
        session,
        action="user.email_verified",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        actor_email=user.email,
        before=before,
        after={"is_email_verified": True},
        ip_address=meta.ip_address,
        user_agent=meta.user_agent,
        request_id=meta.request_id,
    )
    return user


async def reset_password(
    session: AsyncSession, *, raw_token: str, new_password: str, meta: RequestMeta
) -> User:
    user = await consume_verification_token(
        session, raw_token=raw_token, purpose=VerificationPurpose.PASSWORD_RESET
    )
    user.password_hash = hash_password(new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    # A reset is the remedy for a compromised password, so every existing
    # session must die with it.
    revoked = await revoke_all_sessions(session, user_id=user.id, reason="password_reset")

    await audit.record(
        session,
        action="user.password_reset",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        actor_email=user.email,
        context={"sessions_revoked": revoked},
        ip_address=meta.ip_address,
        user_agent=meta.user_agent,
        request_id=meta.request_id,
        only_changes=False,
    )
    return user


async def accept_invite(
    session: AsyncSession,
    *,
    raw_token: str,
    password: str,
    full_name: str | None,
    meta: RequestMeta,
) -> User:
    user = await consume_verification_token(
        session, raw_token=raw_token, purpose=VerificationPurpose.INVITE
    )
    if user.status not in (UserStatus.PENDING_INVITE, UserStatus.ACTIVE):
        raise PermissionDenied("This account cannot be activated.", code="account_inactive")

    user.password_hash = hash_password(password)
    if full_name:
        user.full_name = full_name.strip()
    user.status = UserStatus.ACTIVE
    # Receiving the invite at that address is itself proof of control over it.
    user.is_email_verified = True
    user.email_verified_at = utcnow()

    await audit.record(
        session,
        action="user.invite_accepted",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        actor_email=user.email,
        after={"status": UserStatus.ACTIVE.value},
        ip_address=meta.ip_address,
        user_agent=meta.user_agent,
        request_id=meta.request_id,
        only_changes=False,
    )
    return user


async def change_password(
    session: AsyncSession,
    *,
    user: User,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
    current_refresh_token: str | None = None,
) -> int:
    """Change a signed-in user's password. Returns the number of sessions ended."""
    if not verify_password(current_password, user.password_hash):
        raise AuthenticationError("Current password is incorrect.", code="invalid_credentials")
    if current_password == new_password:
        raise ValidationError(
            "New password must be different from the current one.", code="password_unchanged"
        )

    user.password_hash = hash_password(new_password)
    revoked = await revoke_all_sessions(session, user_id=user.id, reason="password_changed")

    await audit.record(
        session,
        action="user.password_changed",
        resource_type="user",
        resource_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        actor_email=user.email,
        context={"sessions_revoked": revoked},
        ip_address=meta.ip_address,
        user_agent=meta.user_agent,
        request_id=meta.request_id,
        only_changes=False,
    )
    return revoked


# ---------------------------------------------------------------------------
# Presentation helper
# ---------------------------------------------------------------------------
async def build_user_context(session: AsyncSession, user: User) -> dict:
    """Assemble the payload the SPA needs to render for this principal."""
    effective = await load_effective_permissions(
        session, user_id=user.id, organization_id=user.organization_id
    )
    # Fetched explicitly rather than via user.organization: a caller that just
    # committed may hold an instance whose relationships are expired, and a lazy
    # load from async context raises MissingGreenlet.
    org = await session.get(Organization, user.organization_id) if user.organization_id else None
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "organization_id": user.organization_id,
        "organization_name": org.name if org else None,
        "organization_slug": org.slug if org else None,
        "job_title": user.job_title,
        "avatar_url": user.avatar_url,
        "timezone": user.timezone,
        "status": user.status.value,
        "is_email_verified": user.is_email_verified,
        "roles": [
            {"id": r.id, "slug": r.slug, "name": r.name} for r in await load_roles(session, user.id)
        ],
        "permissions": {k: v.value for k, v in effective.grants.items()},
    }


async def require_user_exists(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await get_user_by_id(session, user_id)
    if user is None:
        raise NotFound("User not found.")
    return user
