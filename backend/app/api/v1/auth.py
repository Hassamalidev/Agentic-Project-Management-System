"""Authentication endpoints.

Every route here is unauthenticated except ``/me``, ``/logout`` and
``/change-password``. The unauthenticated ones use :data:`UnscopedDb`, which is
the only place in the codebase permitted to read across tenants.

Enumeration policy: ``/forgot-password`` and ``/resend-verification`` always
return 202 regardless of whether the address exists, so they cannot be used to
discover which emails are registered. ``/register`` deliberately does not follow
that rule - see the note in ``services.auth.register_organization``.
"""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Cookie, Response, status
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, RequestMetaDep, UnscopedDb, commit_unscoped
from app.core.config import settings
from app.core.cookies import clear_refresh_cookie, set_refresh_cookie
from app.core.errors import AuthenticationError
from app.demo import DEMO_ORG_NAME, DEMO_PASSWORD, DEMO_PEOPLE, DEMO_SLUG
from app.models.organization import Organization
from app.models.token import VerificationPurpose
from app.models.user import User, UserStatus
from app.schemas.auth import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    DemoAccount,
    DemoAccountsResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserContext,
    VerifyEmailRequest,
)
from app.schemas.common import ErrorResponse, MessageResponse
from app.services import auth as auth_service
from app.services import email as email_service

log = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)

RefreshCookie = Annotated[str | None, Cookie(alias=settings.refresh_cookie_name)]


async def _token_response(session, user, issued, response: Response) -> TokenResponse:
    """Set the refresh cookie and build the token payload.

    The user is re-read with eager loads because the caller has just committed;
    relying on the in-memory instance's relationships here is what produces
    MissingGreenlet errors during serialization.
    """
    set_refresh_cookie(response, issued.refresh_token)
    user = await auth_service.get_user_by_id(session, user.id) or user
    context = await auth_service.build_user_context(session, user)
    return TokenResponse(
        access_token=issued.access_token,
        expires_at=issued.access_expires_at,
        expires_in=settings.access_token_ttl_minutes * 60,
        user=UserContext(**context),
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an organization and its first Admin",
    responses={409: {"model": ErrorResponse, "description": "Email or slug already in use"}},
)
async def register(
    payload: RegisterRequest,
    response: Response,
    background: BackgroundTasks,
    db: UnscopedDb,
    meta: RequestMetaDep,
) -> TokenResponse:
    user, org, verify_token = await auth_service.register_organization(
        db,
        organization_name=payload.organization_name,
        organization_slug=payload.organization_slug,
        full_name=payload.full_name,
        email=payload.email,
        password=payload.password,
        meta=meta,
    )
    issued = await auth_service.issue_session(db, user=user, meta=meta)
    await commit_unscoped(db)

    # Sent after the response so a slow provider cannot stall signup. On Render's
    # free tier the worker is the same process, so this is best-effort: if the
    # instance is spun down mid-flight the mail is lost and the user re-requests.
    background.add_task(
        email_service.send_email,
        email_service.verification_email(
            to=user.email, full_name=user.full_name, token=verify_token
        ),
    )
    log.info("organization_registered", org=org.slug, user=user.email)
    return await _token_response(db, user, issued, response)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Exchange credentials for an access token + refresh cookie",
)
async def login(
    payload: LoginRequest,
    response: Response,
    db: UnscopedDb,
    meta: RequestMetaDep,
) -> TokenResponse:
    user = await auth_service.authenticate(
        db, email=payload.email, password=payload.password, meta=meta
    )
    issued = await auth_service.issue_session(db, user=user, meta=meta)
    await commit_unscoped(db)
    return await _token_response(db, user, issued, response)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate the refresh cookie and mint a new access token",
)
async def refresh(
    response: Response,
    db: UnscopedDb,
    meta: RequestMetaDep,
    refresh_token: RefreshCookie = None,
) -> TokenResponse:
    if not refresh_token:
        raise AuthenticationError("No session cookie present.", code="refresh_missing")
    try:
        user, issued = await auth_service.rotate_refresh_token(
            db, raw_token=refresh_token, meta=meta
        )
    except AuthenticationError:
        await commit_unscoped(db)  # persist the revocations written by reuse detection
        clear_refresh_cookie(response)
        raise
    await commit_unscoped(db)
    return await _token_response(db, user, issued, response)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the current session",
)
async def logout(
    response: Response,
    db: UnscopedDb,
    refresh_token: RefreshCookie = None,
) -> None:
    """Idempotent: logging out twice, or with no cookie present, still returns 204."""
    if refresh_token:
        await auth_service.revoke_session(db, raw_token=refresh_token, reason="logout")
        await commit_unscoped(db)
    # Returning None lets FastAPI build the 204 and merge the Set-Cookie header
    # this call just wrote onto the injected response.
    clear_refresh_cookie(response)


@router.post(
    "/verify-email",
    response_model=MessageResponse,
    summary="Confirm an email address using the emailed token",
)
async def verify_email(
    payload: VerifyEmailRequest, db: UnscopedDb, meta: RequestMetaDep
) -> MessageResponse:
    user = await auth_service.verify_email(db, raw_token=payload.token, meta=meta)
    await commit_unscoped(db)
    log.info("email_verified", user=user.email)
    return MessageResponse(message="Email address verified.")


@router.post(
    "/resend-verification",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageResponse,
    summary="Re-send the verification email",
)
async def resend_verification(
    payload: ResendVerificationRequest,
    background: BackgroundTasks,
    db: UnscopedDb,
    meta: RequestMetaDep,
) -> MessageResponse:
    if not settings.email_configured:
        # Same reasoning as /forgot-password: the branch is on configuration, so
        # it reveals nothing about the address.
        return MessageResponse(
            message="This server is not set up to send email, so no link can be sent."
        )

    user = await auth_service.get_user_by_email(db, payload.email)
    if user and not user.is_email_verified:
        token = await auth_service.create_verification_token(
            db, user=user, purpose=VerificationPurpose.EMAIL_VERIFICATION
        )
        await commit_unscoped(db)
        background.add_task(
            email_service.send_email,
            email_service.verification_email(to=user.email, full_name=user.full_name, token=token),
        )
    return MessageResponse(message="If that address needs verification, a new link has been sent.")


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ForgotPasswordResponse,
    response_model_exclude_none=True,
    summary="Start a password reset",
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    background: BackgroundTasks,
    db: UnscopedDb,
    meta: RequestMetaDep,
) -> ForgotPasswordResponse:
    """Always 202, so the response cannot be used to discover which addresses
    are registered. See :class:`ForgotPasswordResponse` for the development-only
    field and the two conditions that gate it.
    """
    if not settings.email_configured:
        # No provider on this deployment, so there is no inbox to check. Saying
        # so is safe: the branch is on server configuration, not on the address,
        # so it is identical for a real account and a made-up one and gives an
        # enumerator nothing. No token is minted either; one that cannot be
        # delivered is a row nobody will ever use.
        log.warning("password_reset_unavailable_no_email_provider")
        return ForgotPasswordResponse(
            message=(
                "This server is not set up to send email, so a reset link cannot "
                "be sent. Ask an administrator to set your password."
            )
        )

    dev_url: str | None = None
    user = await auth_service.get_user_by_email(db, payload.email)
    if user and user.password_hash:
        token = await auth_service.create_verification_token(
            db, user=user, purpose=VerificationPurpose.PASSWORD_RESET
        )
        await commit_unscoped(db)
        message = email_service.password_reset_email(
            to=user.email, full_name=user.full_name, token=token
        )
        background.add_task(email_service.send_email, message)
        if _dev_link_allowed():
            dev_url = email_service.reset_link(token)
            log.warning(
                "password_reset_link_returned_to_caller",
                user=user.email,
                reason="console email backend outside production",
            )
    else:
        log.info("password_reset_requested_unknown_email", email=payload.email)

    return ForgotPasswordResponse(
        message="If an account exists for that address, a reset link has been sent.",
        dev_reset_url=dev_url,
    )


def _dev_link_allowed() -> bool:
    """Both conditions, checked independently so either one fails closed."""
    return not settings.is_production and settings.email_backend == "console"


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    summary="Complete a password reset",
)
async def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    db: UnscopedDb,
    meta: RequestMetaDep,
) -> MessageResponse:
    user = await auth_service.reset_password(
        db, raw_token=payload.token, new_password=payload.password, meta=meta
    )
    await commit_unscoped(db)
    clear_refresh_cookie(response)
    log.info("password_reset_completed", user=user.email)
    return MessageResponse(message="Password updated. Sign in with your new password.")


@router.post(
    "/accept-invite",
    response_model=TokenResponse,
    summary="Set a password and activate an invited account",
)
async def accept_invite(
    payload: AcceptInviteRequest,
    response: Response,
    db: UnscopedDb,
    meta: RequestMetaDep,
) -> TokenResponse:
    user = await auth_service.accept_invite(
        db,
        raw_token=payload.token,
        password=payload.password,
        full_name=payload.full_name,
        meta=meta,
    )
    issued = await auth_service.issue_session(db, user=user, meta=meta)
    await commit_unscoped(db)
    return await _token_response(db, user, issued, response)


@router.post(
    "/change-password",
    response_model=MessageResponse,
    summary="Change your own password (ends all sessions)",
)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    principal: CurrentPrincipal,
) -> MessageResponse:
    count = await auth_service.change_password(
        principal.db,
        user=principal.user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        meta=principal.meta,
    )
    await principal.commit()
    clear_refresh_cookie(response)
    return MessageResponse(
        message=f"Password updated. {count} session(s) were signed out - please sign in again."
    )


@router.get(
    "/me",
    response_model=UserContext,
    summary="The signed-in user, their roles and their effective permissions",
)
async def me(principal: CurrentPrincipal) -> UserContext:
    context = await auth_service.build_user_context(principal.db, principal.user)
    return UserContext(**context)


@router.get(
    "/demo-accounts",
    response_model=DemoAccountsResponse,
    summary="Published demo logins, when a demo organization exists",
)
async def demo_accounts(db: UnscopedDb) -> DemoAccountsResponse:
    """List the seeded demo accounts so the sign-in page can offer them.

    Two independent conditions must both hold, and either one disables it:

    1. **This deployment publishes them.** Outside production that is assumed;
       in production it requires ALLOW_DEMO_ACCOUNTS, because these are
       published, weak, shared credentials and a deployment holding real data
       must never advertise them. See `Settings.demo_accounts_visible`.
    2. **The demo organization actually exists**, and each account is confirmed
       present and active. Listing a login that has been deleted would send
       someone to a form that cannot succeed.

    Unauthenticated by necessity: it is read before anyone can sign in. It
    exposes nothing that the seeder does not already print to the console and
    document in the README.
    """
    if not settings.demo_accounts_visible:
        return DemoAccountsResponse(enabled=False)

    org = await db.scalar(select(Organization).where(Organization.slug == DEMO_SLUG))
    if org is None:
        return DemoAccountsResponse(enabled=False)

    # One query for the whole set rather than one per account.
    live = {
        email
        for email in (
            await db.scalars(
                select(User.email).where(
                    User.organization_id == org.id,
                    User.email.in_([p.email for p in DEMO_PEOPLE]),
                    User.status == UserStatus.ACTIVE,
                )
            )
        ).all()
    }
    accounts = [
        DemoAccount(
            email=person.email,
            full_name=person.full_name,
            job_title=person.job_title,
            role_slug=person.role_slug,
            role_name=person.role_name,
            summary=person.summary,
        )
        for person in DEMO_PEOPLE
        if person.email in live
    ]
    if not accounts:
        return DemoAccountsResponse(enabled=False)

    return DemoAccountsResponse(
        enabled=True,
        organization=org.name or DEMO_ORG_NAME,
        password=DEMO_PASSWORD,
        accounts=accounts,
    )
