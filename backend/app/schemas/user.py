"""User management schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.user import UserStatus
from app.schemas.auth import RoleSummary


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None
    email: EmailStr
    full_name: str
    job_title: str | None
    avatar_url: str | None
    timezone: str
    status: UserStatus
    is_email_verified: bool
    last_login_at: datetime | None
    created_at: datetime
    roles: list[RoleSummary] = Field(default_factory=list)


class UserInviteResponse(UserRead):
    """The invited user, plus the activation link when it could not be emailed.

    Populated only where this deployment has no mail provider. The caller is the
    administrator who just created the account and holds ``user:create`` over the
    organization, so handing them the link grants nothing they could not already
    do; without it an invitation on a mail-less deployment is undeliverable and
    the account can never be activated.

    Absent, not null, whenever email is working, so a client cannot use its
    presence to probe the server's configuration.
    """

    invite_url: str | None = None


class UserInviteRequest(BaseModel):
    """Admin-initiated account creation. No password is ever set by the inviter."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    job_title: str | None = Field(default=None, max_length=120)
    role_slugs: list[str] = Field(
        min_length=1,
        max_length=10,
        description="Roles to grant on acceptance, e.g. ['developer'].",
        examples=[["developer"]],
    )


class UserUpdateRequest(BaseModel):
    """Profile fields an Admin may edit. Roles and status have their own endpoints."""

    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    job_title: str | None = Field(default=None, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class ProfileUpdateRequest(BaseModel):
    """The subset of fields any user may change on their own account."""

    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    job_title: str | None = Field(default=None, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=500)


class UserStatusUpdateRequest(BaseModel):
    status: UserStatus = Field(examples=[UserStatus.SUSPENDED])
    reason: str | None = Field(default=None, max_length=500)


class UserRolesUpdateRequest(BaseModel):
    role_slugs: list[str] = Field(
        min_length=0,
        max_length=10,
        description="Replaces the user's role set entirely.",
        examples=[["developer", "project_manager"]],
    )
